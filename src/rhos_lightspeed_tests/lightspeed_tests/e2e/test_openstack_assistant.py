"""End-to-end test for Goose ACP in the OpenStack Assistant pod."""

from datetime import UTC, datetime

import pytest

from rhos_lightspeed_tests.lib.acp import ACPClient, PodExecTransport
from rhos_lightspeed_tests.lib.openshift import (
    create_core_api,
    fetch_pod_logs,
    resolve_pod_name_by_label,
)


class TestOpenStackAssistant:
    @staticmethod
    def ask_goose(config: dict, prompt: str) -> str:
        """Send one prompt to Goose in the assistant pod, return its response."""
        assistant_pod = config["openstack_assistant_pod"]
        openshift_config = config["openshift"]

        with PodExecTransport(
            pod_name=assistant_pod["name"],
            namespace=assistant_pod["namespace"],
            command=["goose", "acp"],
            config=config["openshift"],
            timeout=openshift_config["timeout"],
        ) as transport:
            acp_client = ACPClient(transport)
            acp_client.initialize()
            acp_client.new_session()
            return acp_client.prompt(prompt)

    @staticmethod
    def file_search_completed(
        config: dict, prompt_started: datetime, response_received: datetime
    ) -> bool:
        """Assert the lightspeed-stack pod logged a completed file_search tool call."""
        core_api = create_core_api(config["openshift"])
        rhos_config = config["rhos_lightspeed"]
        lightspeed_stack = rhos_config["lightspeed_stack"]

        pod_name = lightspeed_stack["pod"]
        if not pod_name:
            pod_name = resolve_pod_name_by_label(
                core_api,
                namespace=rhos_config["namespace"],
                label_selector=lightspeed_stack["label_selector"],
            )

        logs = fetch_pod_logs(
            core_api,
            pod_name=pod_name,
            namespace=rhos_config["namespace"],
            container=lightspeed_stack["container"],
            since=prompt_started,
            until=response_received,
        )

        # Debug-level line logged by lightspeed-stack when a server-side file_search
        # tool call completes. The line is emitted before server-side tool output is
        # filtered from the client-visible stream, so it is present even though Goose
        # itself never observes the tool call.
        file_search_completed_log = (
            "Processing streaming chunk, type: response.file_search_call.completed"
        )

        return any(file_search_completed_log in line for line in logs.splitlines())

    @pytest.mark.openstack_assistant
    def test_basic_prompt(self, config):
        """Goose ACP returns a non-empty response to a plain query."""
        response = self.ask_goose(config, config["query"]["default_question"])
        assert response.strip(), "Goose returned an empty response"

    # TODO: Add @pytest.mark.llm_dependent to this test and remove the xfail
    # once OSPRH-40297 is resolved. Because CI currently uses a mock LLM and
    # skips llm_dependent tests, this test must remain unmarked so the first
    # two variations still run to verify that Goose handles the mock LLM's
    # enforced file_search calls without errors.
    @pytest.mark.parametrize(
        ("prompt", "expect_file_search"),
        [
            ("What is nova in OpenStack? You MUST use the file_search tool.", True),
            ("What is nova in OpenStack?", True),
            pytest.param(
                "Hi!",
                False,
                marks=pytest.mark.xfail(
                    reason="Waiting for OSPRH-40297 to get resolved.", strict=True
                ),
            ),
        ],
    )
    @pytest.mark.openstack_assistant
    def test_file_search_tool_usage(self, config, prompt, expect_file_search):
        """Goose ACP answers a question and completes a file_search call if expected."""
        prompt_started = datetime.now(UTC)
        response = self.ask_goose(config, prompt)
        response_received = datetime.now(UTC)

        assert response.strip(), "Goose returned an empty response"
        file_search_call_pass = expect_file_search == self.file_search_completed(
            config,
            prompt_started=prompt_started,
            response_received=response_received,
        )

        if not file_search_call_pass:
            if expect_file_search:
                pytest.fail(
                    f"No completed file_search tool call found in lightspeed-stack pod "
                    f"logs between {prompt_started.isoformat()} and "
                    f"{response_received.isoformat()}. Check that "
                    "OpenStackLightspeed.spec.lcore.logLevel=DEBUG for OpenStack Lightspeed."
                )
            else:
                pytest.fail(
                    "A completed file_search tool call was found in lightspeed-stack pod."
                )
