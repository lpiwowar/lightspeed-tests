"""Configuration management for RHOS Lightspeed tests."""

import os
from pathlib import Path

import yaml

DEFAULT_CONFIG_PATH = Path(__file__).with_name("default.yaml")


def load_config(config_path: str | None = None) -> dict:
    path = Path(config_path) if config_path else DEFAULT_CONFIG_PATH
    with open(path) as f:
        config = yaml.safe_load(f)

    config["rhos_lightspeed"]["base_url"] = os.environ.get(
        "RHOS_LIGHTSPEED_URL",
        config["rhos_lightspeed"]["base_url"],
    )

    config["rhos_lightspeed"]["token"] = os.environ.get(
        "RHOS_LIGHTSPEED_TOKEN",
        "",
    )

    rhos_lightspeed = config["rhos_lightspeed"]
    rhos_lightspeed["namespace"] = os.environ.get(
        "RHOS_LIGHTSPEED_NAMESPACE",
        rhos_lightspeed.get("namespace", ""),
    )

    lightspeed_stack = rhos_lightspeed.setdefault("lightspeed_stack", {})
    lightspeed_stack["pod"] = os.environ.get(
        "RHOS_LIGHTSPEED_STACK_POD",
        lightspeed_stack.get("pod", ""),
    )
    lightspeed_stack["container"] = os.environ.get(
        "RHOS_LIGHTSPEED_STACK_CONTAINER",
        lightspeed_stack.get("container", ""),
    )
    lightspeed_stack["label_selector"] = os.environ.get(
        "RHOS_LIGHTSPEED_STACK_LABEL_SELECTOR",
        lightspeed_stack.get("label_selector", ""),
    )

    goose = config.setdefault("goose", {})
    goose["model"] = os.environ.get("RHOS_LIGHTSPEED_MODEL", goose.get("model", ""))

    prometheus = config.setdefault("prometheus", {})
    prometheus["url"] = os.environ.get(
        "RHOS_LIGHTSPEED_PROMETHEUS_URL", prometheus.get("url", "")
    )
    prometheus["ca_cert_path"] = os.environ.get(
        "RHOS_LIGHTSPEED_PROMETHEUS_CA_CERT_PATH",
        prometheus.get("ca_cert_path", ""),
    )
    prometheus["api_timeout"] = float(
        os.environ.get(
            "RHOS_LIGHTSPEED_PROMETHEUS_API_TIMEOUT",
            prometheus.get("api_timeout", 10),
        )
    )
    prometheus["scrape_timeout"] = float(
        os.environ.get(
            "RHOS_LIGHTSPEED_PROMETHEUS_SCRAPE_TIMEOUT",
            prometheus.get("scrape_timeout", 120),
        )
    )

    openshift = config.setdefault("openshift", {})
    openshift["service_account_token_path"] = os.environ.get(
        "RHOS_LIGHTSPEED_OPENSHIFT_SERVICE_ACCOUNT_TOKEN_PATH",
        openshift.get("service_account_token_path", ""),
    )
    openshift["api_server_ca_cert_path"] = os.environ.get(
        "RHOS_LIGHTSPEED_OPENSHIFT_API_SERVER_CA_CERT_PATH",
        openshift.get("api_server_ca_cert_path", ""),
    )
    openshift["kubeconfig_path"] = os.environ.get(
        "RHOS_LIGHTSPEED_OPENSHIFT_KUBECONFIG_PATH",
        openshift.get("kubeconfig_path", ""),
    )
    openshift["timeout"] = int(
        os.environ.get(
            "RHOS_LIGHTSPEED_OPENSHIFT_TIMEOUT",
            openshift.get("timeout", 300),
        )
    )

    assistant_pod = config.setdefault("openstack_assistant_pod", {})
    assistant_pod["namespace"] = os.environ.get(
        "RHOS_LIGHTSPEED_OPENSTACK_ASSISTANT_POD_NAMESPACE",
        assistant_pod.get("namespace", ""),
    )
    assistant_pod["name"] = os.environ.get(
        "RHOS_LIGHTSPEED_OPENSTACK_ASSISTANT_POD_NAME",
        assistant_pod.get("name", ""),
    )

    return config
