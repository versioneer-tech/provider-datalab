#!/usr/bin/env bash
# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

set -Eeuo pipefail

INTEGRATION_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib.bash
source "${INTEGRATION_DIR}/lib.bash"
# shellcheck source=runtime.bash
source "${INTEGRATION_DIR}/runtime.bash"

: "${KEEP_S3_RESOURCES:=0}"
readonly S3_DATALAB=verify-s3
runtime_namespace=""
client_image=""
work_directory="$(mktemp -d /tmp/datalab-s3.XXXXXX)"

cleanup_local() {
  rm -rf "${work_directory}"
}
trap cleanup_local EXIT

show_s3_diagnostics() {
  kube get datalabs.versioneer.at "${S3_DATALAB}" --namespace workspace || true
  kube get objects.kubernetes.m.crossplane.io --namespace workspace \
    --selector "crossplane.io/composite=${S3_DATALAB}" || true
  kube get pods --namespace keycloak || true
  kube get gateway --namespace projectcontour || true
  if [[ -n "${runtime_namespace}" ]]; then
    kube get pods,httproutes,services,networkpolicies --namespace "${runtime_namespace}" || true
    kube get events --namespace "${runtime_namespace}" --sort-by=.lastTimestamp | tail -30 || true
    kube logs deployment/data-s3 --namespace "${runtime_namespace}" --all-containers --tail=30 || true
  fi
}

report_s3_failure() {
  local result=$?
  trap - ERR
  show_s3_diagnostics
  printf 'S3 verification resources were kept for diagnosis.\n' >&2
  exit "${result}"
}
trap report_s3_failure ERR

install_s3_prerequisites() {
  if [[ "${1:-}" == --exports-only ]]; then
    log 'Reusing the Keycloak, MinIO, and Gateway test services'
    kube get deployment/keycloak --namespace keycloak >/dev/null
    kube get service/default-hl --namespace minio >/dev/null
    kube wait gateway/verify-s3 --namespace projectcontour --for=condition=Programmed --timeout=60s
    apply_environment_config "${MANIFEST_DIR}/s3/environmentconfig.yaml"
    return
  fi
  create_ingress_certificate
  log 'Checking the Contour Gateway provisioner and Keycloak test realm'
  python3 "${REPO_ROOT}/scripts/components.py" contour-provisioner --manifest | \
    kube apply --server-side -f -
  wait_for_crd_established gateways.gateway.networking.k8s.io
  kube rollout status deployment/contour-gateway-provisioner --namespace projectcontour --timeout=10m
  kube apply -f "${MANIFEST_DIR}/s3/gateway.yaml"
  kube apply -f "${MANIFEST_DIR}/s3/keycloak.yaml"
  kube rollout status deployment/keycloak --namespace keycloak --timeout=15m
  kube wait gateway/verify-s3 --namespace projectcontour --for=condition=Programmed --timeout=10m
  kube wait deployment --namespace projectcontour --selector gateway.networking.k8s.io/gateway-name=verify-s3 \
    --for=condition=Available --timeout=10m
  apply_environment_config "${MANIFEST_DIR}/s3/environmentconfig.yaml"
}

build_client() {
  local digest
  if [[ -n "${S3_CLIENT_IMAGE:-}" ]]; then
    client_image="${S3_CLIENT_IMAGE}"
    return
  fi
  require_command docker
  digest="$(cat "${REPO_ROOT}/tests/s3/"{Dockerfile,s3-credentials.py,e2e.py,exports.py,requirements.txt} | sha256sum | cut -c1-16)"
  client_image="$(test_image_name "verify-s3-client:${digest}")"
  mkdir -p "${work_directory}/docker"
  if ! DOCKER_CONFIG="${work_directory}/docker" docker image inspect "${client_image}" >/dev/null 2>&1; then
    log 'Building the S3 SDK test client'
    mkdir -p "${work_directory}/build/tests/s3"
    cp "${REPO_ROOT}/tests/s3/"{s3-credentials.py,e2e.py,exports.py,requirements.txt} "${work_directory}/build/tests/s3/"
    DOCKER_CONFIG="${work_directory}/docker" docker build --provenance=false --tag "${client_image}" \
      --file "${REPO_ROOT}/tests/s3/Dockerfile" "${work_directory}/build"
  fi
  publish_test_image "${client_image}" "${work_directory}/docker"
}

verify_s3() {
  local gateway_service gateway_ip certificate
  kube apply -f "${MANIFEST_DIR}/s3/datalab.yaml"
  # Remove the export added by a prior run.
  kube patch datalabs.versioneer.at/verify-s3 --namespace workspace --type=merge \
    --patch '{"spec":{"s3":{"exports":{"project-b":null}}}}'
  runtime_namespace="$(wait_for_runtime_namespace "${S3_DATALAB}")"
  # Wait for the composed resources before starting the client.
  kube wait deployment/data-s3 --namespace "${runtime_namespace}" --for=create --timeout=10m
  kube rollout status deployment/data-s3 --namespace "${runtime_namespace}" --timeout=10m
  kube wait deployment/package-r --namespace "${runtime_namespace}" --for=create --timeout=10m
  kube rollout status deployment/package-r --namespace "${runtime_namespace}" --timeout=10m
  kube wait datalabs.versioneer.at/verify-s3 --namespace workspace --for=condition=Ready --timeout=10m

  kube delete pod verify-s3-client --namespace "${runtime_namespace}" --ignore-not-found --wait=true
  verify_workload_probes "${runtime_namespace}"

  gateway_service="$(kube get services --namespace projectcontour \
    --selector gateway.networking.k8s.io/gateway-name=verify-s3 -o json | \
    jq -er '[.items[] | select(any(.spec.ports[]; .port == 443)) | .metadata.name] |
      if length == 1 then .[0] else error("Expected one HTTPS Gateway Service") end')"
  [[ -n "${gateway_service}" ]]
  gateway_ip="$(kube get service "${gateway_service}" --namespace projectcontour -o jsonpath='{.spec.clusterIP}')"
  certificate="${work_directory}/tls.crt"
  kube get secret wildcard-tls --namespace workspace -o jsonpath='{.data.tls\.crt}' | base64 --decode >"${certificate}"
  kube create configmap verify-s3-ca --namespace "${runtime_namespace}" --from-file="tls.crt=${certificate}" \
    --dry-run=client -o yaml | kube apply -f -
  copy_test_pull_secret "${runtime_namespace}"
  render_template "${MANIFEST_DIR}/s3/client.yaml" \
    RUNTIME_NAMESPACE "${runtime_namespace}" GATEWAY_IP "${gateway_ip}" \
    S3_CLIENT_IMAGE "${client_image}" IMAGE_PULL_SECRETS "$(test_image_pull_secrets)" \
    >"${work_directory}/client.yaml"
  # Retain the last concrete manifest in a cluster ConfigMap for diagnosis.
  kube create configmap verify-s3-client-manifest --namespace "${runtime_namespace}" \
    --from-file="client.yaml=${work_directory}/client.yaml" --dry-run=client -o yaml | kube apply -f -
  kube apply -f "${work_directory}/client.yaml"
  kube wait pod/verify-s3-client --namespace "${runtime_namespace}" --for=condition=Ready --timeout=5m
  if [[ "${1:-}" == --exports-only ]]; then
    verify_exports
    return
  fi
  kube exec verify-s3-client --namespace "${runtime_namespace}" -- python -u /test/e2e.py
  verify_exports

  log 'Checking watched OAuth Secret updates and recovery'
  python3 "${INTEGRATION_DIR}/verify-oauth-watch.py" \
    --kubeconfig "${PROVIDER_DATALAB_KUBECONFIG}" --context "${KUBECTL_CONTEXT}" --namespace "${runtime_namespace}"
  kube exec verify-s3-client --namespace "${runtime_namespace}" -- python -u /test/e2e.py

  verify_empty_exports
  kube apply -f "${MANIFEST_DIR}/s3/datalab.yaml"
  kube wait deployment/data-s3 --namespace "${runtime_namespace}" --for=create --timeout=5m
  kube rollout status deployment/data-s3 --namespace "${runtime_namespace}" --timeout=5m
  kube rollout status deployment/package-r --namespace "${runtime_namespace}" --timeout=5m
  kube wait datalabs.versioneer.at/verify-s3 --namespace workspace --for=condition=Ready --timeout=5m

  verify_disabled_s3
}

verify_disabled_s3() {
  log 'Disabling environment S3 and checking browser-only Gateway exposure'
  kube patch environmentconfig datalab-custom --type=merge \
    --patch '{"data":{"httpRoute":{"enableS3":false}}}'
  kube wait deployment/data-s3 --namespace "${runtime_namespace}" --for=delete --timeout=5m
  local deadline=$((SECONDS + 120))
  until kube get httproute/data --namespace "${runtime_namespace}" -o json | jq -e '
    (.spec.rules | length == 1) and
    (.spec.rules[0].backendRefs[0].name == "package-r") and
    (.spec.rules[0].backendRefs[0].port == 4180)
  ' >/dev/null; do
    ((SECONDS < deadline)) || return 1
    sleep 2
  done
  # The previous Datalab Ready condition can stay true during this rollout.
  kube rollout status deployment/package-r --namespace "${runtime_namespace}" --timeout=5m
  kube wait datalabs.versioneer.at/verify-s3 --namespace workspace --for=condition=Ready --timeout=5m
  [[ "$(kube get ingresses --namespace "${runtime_namespace}" -o json | jq '.items | length')" == 0 ]]
  kube exec verify-s3-client --namespace "${runtime_namespace}" -- python -u /test/e2e.py --browser-only
}

verify_exports() {
  local process deadline phase original current
  deadline=$((SECONDS + 180))
  until kube exec deployment/data-s3 --namespace "${runtime_namespace}" --container gateway -- sh -c \
    'test -f /etc/datalab/s3-profiles/verify-s3.s3.project-a.json && test ! -f /etc/datalab/s3-profiles/verify-s3.s3.project-b.json' 2>/dev/null; do
    ((SECONDS < deadline)) || return 1
    sleep 2
  done
  original="$(kube get pods --namespace "${runtime_namespace}" --selector app.kubernetes.io/name=data-s3 -o json | jq -r '.items[0].metadata.uid')"
  kube exec verify-s3-client --namespace "${runtime_namespace}" -- python -u /test/exports.py >"${work_directory}/exports.log" 2>&1 &
  process=$!
  for phase in add remove done; do
    deadline=$((SECONDS + 300))
    until [[ "$(kube exec verify-s3-client --namespace "${runtime_namespace}" -- cat /tmp/s3-export-phase 2>/dev/null || true)" == "${phase}" ]]; do
      if ! kill -0 "${process}" 2>/dev/null; then
        cat "${work_directory}/exports.log"
        wait "${process}"
        return 1
      fi
      ((SECONDS < deadline)) || { cat "${work_directory}/exports.log"; return 1; }
      sleep 2
    done
    case "${phase}" in
      add)
        kube patch datalabs.versioneer.at/verify-s3 --namespace workspace --type=merge \
          --patch '{"spec":{"s3":{"exports":{"project-b":{"source":{"bucket":"verify-s3-exports","prefix":"project-b/"}}}}}}'
        kube exec verify-s3-client --namespace "${runtime_namespace}" -- sh -c 'printf added > /tmp/s3-export-action'
        ;;
      remove)
        kube patch datalabs.versioneer.at/verify-s3 --namespace workspace --type=merge \
          --patch '{"spec":{"s3":{"exports":{"project-a":null}}}}'
        kube exec verify-s3-client --namespace "${runtime_namespace}" -- sh -c 'printf removed > /tmp/s3-export-action'
        ;;
    esac
  done
  wait "${process}"
  cat "${work_directory}/exports.log"
  current="$(kube get pods --namespace "${runtime_namespace}" --selector app.kubernetes.io/name=data-s3 -o json | jq -r '.items[0].metadata.uid')"
  [[ "${current}" == "${original}" ]]
  printf 'PASS the S3 Pod UID is unchanged after export addition and removal.\n'
}

verify_empty_exports() {
  local deadline=$((SECONDS + 300))
  log 'Removing every export and checking that only the browser remains'
  kube patch datalabs.versioneer.at/verify-s3 --namespace workspace --type=json \
    --patch '[{"op":"replace","path":"/spec/s3/exports","value":{}}]'
  kube wait deployment/data-s3 --namespace "${runtime_namespace}" --for=delete --timeout=5m
  until kube get httproute/data --namespace "${runtime_namespace}" -o json | jq -e '
    [.spec.rules[].backendRefs[].name] == ["package-r"]
  ' >/dev/null && \
    kube get service,configmap --namespace "${runtime_namespace}" -o json | jq -e '
      [.items[] | select(.metadata.name | startswith("data-s3"))] | length == 0
    ' >/dev/null && \
    kube get roles.role.keycloak.m.crossplane.io,clientscopes.openidclient.keycloak.m.crossplane.io \
      --namespace workspace -o json | jq -e '
      [.items[] | select(.metadata.name | startswith("verify-s3.s3."))] | length == 0
    ' >/dev/null && \
    kube get datalabs.versioneer.at/verify-s3 --namespace workspace -o json | jq -e '
      (.status.exports == []) and (.status | has("s3") | not)
    ' >/dev/null; do
    ((SECONDS < deadline)) || return 1
    sleep 2
  done
  kube rollout status deployment/package-r --namespace "${runtime_namespace}" --timeout=5m
  kube exec verify-s3-client --namespace "${runtime_namespace}" -- python -u /test/e2e.py --browser-only --no-public-share
  printf 'PASS empty exports remove the S3 workload, route, configuration, and profile grants.\n'
}

main() {
  if (($# > 1)) || [[ "${1:-}" != "" && "${1:-}" != --exports-only ]]; then
    printf 'Usage: %s [--exports-only]\n' "$0" >&2
    exit 2
  fi
  require_cluster
  require_command jq
  require_command openssl
  build_client
  install_s3_prerequisites "${1:-}"
  verify_s3 "${1:-}"
  if [[ "${KEEP_S3_RESOURCES}" != 1 ]]; then
    kube delete datalabs.versioneer.at/verify-s3 --namespace workspace --wait=false
    kube wait datalabs.versioneer.at/verify-s3 --namespace workspace --for=delete --timeout=10m
    kube delete secret/verify-s3 --namespace workspace --ignore-not-found
  fi
}

main "$@"
