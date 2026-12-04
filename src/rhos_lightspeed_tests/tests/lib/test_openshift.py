"""Unit tests for the OpenShift cluster access helpers."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from kubernetes import client
from kubernetes.config.config_exception import ConfigException

from rhos_lightspeed_tests.lib import openshift

OPENSHIFT_CONFIG = {
    "service_account_token_path": "/var/run/secrets/token",
    "api_server_ca_cert_path": "/var/run/secrets/ca.crt",
    "kubeconfig_path": "",
}


class FakeCoreApi(client.CoreV1Api):
    """Stand-in for CoreV1Api, recording calls and returning canned data.

    Subclasses the real client so it satisfies the ``CoreV1Api`` parameter
    types of the lib helpers. The parent constructor is deliberately not
    called: it would build an ``ApiClient`` and default configuration,
    and an accidental call to an unfaked method already fails loudly with
    an ``AttributeError`` on the missing ``api_client``.
    """

    def __init__(self, logs: str = "", pods: list[Any] | None = None) -> None:
        self.logs = logs
        self.pods = pods if pods is not None else []
        self.log_calls: list[dict[str, Any]] = []
        self.list_calls: list[dict[str, Any]] = []

    def read_namespaced_pod_log(self, *args: Any, **kwargs: Any) -> str:
        self.log_calls.append({"args": args, "kwargs": kwargs})
        return self.logs

    def list_namespaced_pod(self, *args: Any, **kwargs: Any) -> Any:
        self.list_calls.append({"args": args, "kwargs": kwargs})
        return SimpleNamespace(items=self.pods)


def _fake_pod(
    name: str | None = None, *, metadataless: bool = False
) -> SimpleNamespace:
    """Build a stand-in V1Pod; ``name=None`` yields a pod with no name."""
    if metadataless:
        return SimpleNamespace(metadata=None)
    return SimpleNamespace(metadata=SimpleNamespace(name=name))


def _patch_incluster_loader(
    monkeypatch: pytest.MonkeyPatch, *, fail: bool = False
) -> dict[str, Any]:
    """Replace ``InClusterConfigLoader`` with a recording fake."""
    loaded: dict[str, Any] = {"calls": 0}

    def fake_loader(token_filename: str, cert_filename: str) -> SimpleNamespace:
        loaded["calls"] += 1
        loaded["token_filename"] = token_filename
        loaded["cert_filename"] = cert_filename

        def load_and_set(config: client.Configuration) -> None:
            loaded["config"] = config
            if fail:
                raise ConfigException("not running in cluster")

        return SimpleNamespace(load_and_set=load_and_set)

    monkeypatch.setattr(openshift, "InClusterConfigLoader", fake_loader)
    return loaded


def _patch_kube_config_loader(
    monkeypatch: pytest.MonkeyPatch,
) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []

    def fake_load_kube_config(
        config_file: str | None, client_configuration: client.Configuration
    ) -> None:
        calls.append(
            {"config_file": config_file, "client_configuration": client_configuration}
        )

    monkeypatch.setattr(openshift, "load_kube_config", fake_load_kube_config)
    return calls


def _patch_api_constructors(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Replace ``ApiClient``/``CoreV1Api`` constructors with recording fakes."""
    created: dict[str, Any] = {}

    def fake_api_client(config: client.Configuration) -> SimpleNamespace:
        return SimpleNamespace(config=config)

    def fake_core_v1_api(api_client: SimpleNamespace) -> SimpleNamespace:
        created["api_client"] = api_client
        return SimpleNamespace(api_client=api_client)

    monkeypatch.setattr(openshift.client, "ApiClient", fake_api_client)
    monkeypatch.setattr(openshift.client, "CoreV1Api", fake_core_v1_api)
    return created


class TestCreateCoreApi:
    def test_uses_in_cluster_service_account_credentials(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        loaded = _patch_incluster_loader(monkeypatch)
        kube_calls = _patch_kube_config_loader(monkeypatch)
        created = _patch_api_constructors(monkeypatch)

        openshift.create_core_api(OPENSHIFT_CONFIG)

        assert loaded["calls"] == 1
        assert (
            loaded["token_filename"] == OPENSHIFT_CONFIG["service_account_token_path"]
        )
        assert loaded["cert_filename"] == OPENSHIFT_CONFIG["api_server_ca_cert_path"]
        assert kube_calls == []
        assert created["api_client"].config is loaded["config"]

    def test_falls_back_to_kubeconfig_outside_the_cluster(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        loaded = _patch_incluster_loader(monkeypatch, fail=True)
        kube_calls = _patch_kube_config_loader(monkeypatch)
        created = _patch_api_constructors(monkeypatch)

        openshift.create_core_api(OPENSHIFT_CONFIG)

        assert len(kube_calls) == 1
        assert kube_calls[0]["config_file"] is None
        assert kube_calls[0]["client_configuration"] is loaded["config"]
        assert created["api_client"].config is loaded["config"]

    def test_passes_the_kubeconfig_path_when_configured(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        loaded = _patch_incluster_loader(monkeypatch, fail=True)
        kube_calls = _patch_kube_config_loader(monkeypatch)
        created = _patch_api_constructors(monkeypatch)

        openshift.create_core_api(
            {**OPENSHIFT_CONFIG, "kubeconfig_path": "/kube/config"}
        )

        assert kube_calls[0]["config_file"] == "/kube/config"
        assert kube_calls[0]["client_configuration"] is loaded["config"]
        assert created["api_client"].config is loaded["config"]


class TestResolvePodNameByLabel:
    def test_returns_the_name_of_the_single_matching_pod(self) -> None:
        core_api = FakeCoreApi(pods=[_fake_pod("pod-0")])

        name = openshift.resolve_pod_name_by_label(
            core_api, namespace="openstack", label_selector="app=x"
        )

        assert name == "pod-0"
        assert core_api.list_calls[0]["args"] == ("openstack",)
        assert core_api.list_calls[0]["kwargs"] == {"label_selector": "app=x"}

    def test_raises_when_no_pod_matches(self) -> None:
        core_api = FakeCoreApi()

        with pytest.raises(LookupError, match="found 0"):
            openshift.resolve_pod_name_by_label(
                core_api, namespace="openstack", label_selector="app=x"
            )

    def test_raises_when_more_than_one_pod_matches(self) -> None:
        core_api = FakeCoreApi(pods=[_fake_pod("a-pod"), _fake_pod("b-pod")])

        with pytest.raises(LookupError, match="found 2"):
            openshift.resolve_pod_name_by_label(
                core_api, namespace="openstack", label_selector="app=x"
            )

    def test_raises_when_the_pod_has_no_metadata(self) -> None:
        core_api = FakeCoreApi(pods=[_fake_pod(metadataless=True)])

        with pytest.raises(LookupError, match="no metadata"):
            openshift.resolve_pod_name_by_label(
                core_api, namespace="openstack", label_selector="app=x"
            )


class TestFetchPodLogs:
    def test_returns_the_pod_logs(self) -> None:
        core_api = FakeCoreApi(logs="line1\nline2\n")
        # 120s in the past; the exact second count depends on when the call
        # runs, so it is asserted as a range below.
        since = datetime.now(UTC) - timedelta(seconds=120)

        logs = openshift.fetch_pod_logs(
            core_api,
            pod_name="lightspeed-stack-deployment-abc",
            namespace="openstack",
            container="lightspeed-stack",
            since=since,
            tail_lines=1000,
        )

        assert logs == "line1\nline2"
        assert core_api.log_calls[0]["args"] == (
            "lightspeed-stack-deployment-abc",
            "openstack",
        )
        kwargs = core_api.log_calls[0]["kwargs"]
        assert kwargs["container"] == "lightspeed-stack"
        assert kwargs["tail_lines"] == 1000
        assert kwargs["timestamps"] is True
        assert 115 <= kwargs["since_seconds"] <= 125

    def test_restricts_lines_to_the_time_window(self) -> None:
        core_api = FakeCoreApi(
            logs=(
                "2026-12-04T17:15:58.000000000Z before the window\n"
                "2026-12-04T17:16:00.000000000Z inside the window\n"
                "2026-12-04T17:16:30.000000000Z after the window\n"
            )
        )

        logs = openshift.fetch_pod_logs(
            core_api,
            pod_name="pod-0",
            namespace="openstack",
            since=datetime(2026, 12, 4, 17, 15, 59, tzinfo=UTC),
            until=datetime(2026, 12, 4, 17, 16, 10, tzinfo=UTC),
        )

        assert logs == "2026-12-04T17:16:00.000000000Z inside the window"

    def test_window_bounds_are_inclusive(self) -> None:
        core_api = FakeCoreApi(
            logs=(
                "2026-12-04T17:16:00.000000000Z at since\n"
                "2026-12-04T17:16:10.000000000Z at until\n"
            )
        )

        logs = openshift.fetch_pod_logs(
            core_api,
            pod_name="pod-0",
            namespace="openstack",
            since=datetime(2026, 12, 4, 17, 16, 0, tzinfo=UTC),
            until=datetime(2026, 12, 4, 17, 16, 10, tzinfo=UTC),
        )

        assert logs.splitlines() == [
            "2026-12-04T17:16:00.000000000Z at since",
            "2026-12-04T17:16:10.000000000Z at until",
        ]

    def test_keeps_lines_without_a_parseable_timestamp(self) -> None:
        """Unstamped lines cannot be proven outside the window, so they stay."""
        core_api = FakeCoreApi(
            logs=(
                "unstamped line\n2026-12-04T17:16:30.000000000Z stamped after until\n"
            )
        )

        logs = openshift.fetch_pod_logs(
            core_api,
            pod_name="pod-0",
            namespace="openstack",
            since=datetime(2026, 12, 4, 17, 16, 0, tzinfo=UTC),
            until=datetime(2026, 12, 4, 17, 16, 10, tzinfo=UTC),
        )

        assert logs == "unstamped line"

    def test_caps_the_window_with_until_only(self) -> None:
        core_api = FakeCoreApi(
            logs=(
                "2026-12-04T17:15:58.000000000Z before until\n"
                "2026-12-04T17:16:30.000000000Z after until\n"
            )
        )

        logs = openshift.fetch_pod_logs(
            core_api,
            pod_name="pod-0",
            namespace="openstack",
            until=datetime(2026, 12, 4, 17, 16, 10, tzinfo=UTC),
        )

        assert logs == "2026-12-04T17:15:58.000000000Z before until"
        # No since: the server-side cut must stay disabled.
        assert core_api.log_calls[0]["kwargs"]["since_seconds"] is None

    def test_fetches_all_lines_by_default(self) -> None:
        raw_logs = (
            "2026-12-04T17:15:58.000000000Z INFO: app-server listening on :8080\n"
            "2026-12-04T17:16:00.000000000Z DEBUG: Processing streaming chunk, "
            "type: response.file_search_call.completed\n"
            "2026-12-04T17:16:30.000000000Z INFO: response finished\n"
        )
        core_api = FakeCoreApi(logs=raw_logs)

        logs = openshift.fetch_pod_logs(
            core_api, pod_name="pod-0", namespace="openstack"
        )

        assert logs == raw_logs
        assert core_api.log_calls[0]["kwargs"] == {
            "container": None,
            "since_seconds": None,
            "tail_lines": None,
            "timestamps": True,
        }
