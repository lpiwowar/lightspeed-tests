"""OpenShift/Kubernetes cluster access helpers for lightspeed-tests."""

from collections.abc import Mapping
from datetime import UTC, datetime

from kubernetes import client
from kubernetes.config.config_exception import ConfigException
from kubernetes.config.incluster_config import InClusterConfigLoader
from kubernetes.config.kube_config import load_kube_config


def create_core_api(openshift_config: Mapping[str, str]) -> client.CoreV1Api:
    """Build a ``CoreV1Api`` client from in-cluster or kubeconfig credentials.

    Prefers in-cluster service-account credentials and falls back to a
    kubeconfig file when not running inside a cluster.

    Args:
        openshift_config: Parsed global configuration for lightspeed-tests.
            Must contain the keys ``service_account_token_path`` and
            ``api_server_ca_cert_path`` (optionally ``kubeconfig_path``).

    Returns:
        A ``CoreV1Api`` client bound to the resolved credentials.
    """
    cfg = client.Configuration()
    try:
        InClusterConfigLoader(
            token_filename=openshift_config["service_account_token_path"],
            cert_filename=openshift_config["api_server_ca_cert_path"],
        ).load_and_set(cfg)
    except ConfigException:
        load_kube_config(
            config_file=openshift_config.get("kubeconfig_path") or None,
            client_configuration=cfg,
        )
    return client.CoreV1Api(client.ApiClient(cfg))


def resolve_pod_name_by_label(
    core_api: client.CoreV1Api,
    namespace: str,
    label_selector: str,
) -> str:
    """Resolve a pod name using a label selector.

    Args:
        core_api: Client used to list pods, e.g. from :func:`create_core_api`.
        namespace: Namespace to list pods in.
        label_selector: Selector matching the target pod.

    Returns:
        The resolved pod name.

    Raises:
        LookupError: Not exactly one pod matches, or it has no metadata.
    """
    matching_pods = core_api.list_namespaced_pod(
        namespace, label_selector=label_selector
    ).items
    if len(matching_pods) != 1:
        raise LookupError(
            f"Expected exactly one pod matching '{label_selector}' in "
            f"namespace '{namespace}', found {len(matching_pods)}"
        )
    pod = matching_pods[0]
    if pod.metadata is None:
        raise LookupError("Matching pod has no metadata")
    return str(pod.metadata.name)


def _in_time_window(line: str, since: datetime | None, until: datetime | None) -> bool:
    """Check whether a log line's Kubernetes timestamp falls in a window.

    Lines without a parseable timestamp are considered inside the window:
    they cannot be proven stale, and dropping them could discard real log
    lines over a parsing quirk.
    """

    try:
        timestamp = datetime.fromisoformat(line.split(" ", 1)[0])
    except ValueError:
        return True

    if since is not None and timestamp < since:
        return False
    return until is None or timestamp <= until


def fetch_pod_logs(
    core_api: client.CoreV1Api,
    pod_name: str,
    namespace: str,
    container: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    tail_lines: int | None = None,
) -> str:
    """Fetch the logs of a pod container, restricted to a time window.

    Args:
        core_api: Client used to read logs, e.g. from :func:`create_core_api`.
        pod_name: Name of the target pod.
        namespace: Namespace containing the target pod.
        container: Target container, or the pod's only one when ``None``.
        since: Lower (inclusive) UTC bound on each line's timestamp.
        until: Upper (inclusive) UTC bound on each line's timestamp.
        tail_lines: Only return this number of most recent lines.

    Returns:
        The windowed log lines, each prefixed with its timestamp. Lines
        without a parseable timestamp are kept; without ``since``/``until``
        the raw logs are returned.
    """
    since_seconds = None
    if since is not None:
        since_seconds = max(1, int((datetime.now(UTC) - since).total_seconds()))

    logs = str(
        core_api.read_namespaced_pod_log(
            pod_name,
            namespace,
            container=container,
            since_seconds=since_seconds,
            tail_lines=tail_lines,
            timestamps=True,
        )
    )

    if since is None and until is None:
        return logs
    return "\n".join(
        line for line in logs.splitlines() if _in_time_window(line, since, until)
    )
