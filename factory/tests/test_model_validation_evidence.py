"""Compatibility evidence belongs to the exact model/profile and tested abilities."""
import io
import json
import os
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from pipeline import model_catalog, model_selection


class ModelValidationEvidence(unittest.TestCase):
    model = "checked-model:latest"

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.factory = self.root / "factory"
        (self.factory / "config").mkdir(parents=True)
        defaults = {role: {"model": self.model, "provider": "ollama"}
                    for role in ("planner", "worker", "consultant")}
        (self.factory / "config/models.json").write_text(json.dumps(defaults))
        self.profile = self.root / "pi"
        self.profile.mkdir()
        self.profile_file = self.profile / "models.json"
        self.profile_data = {"providers": {"ollama": {
            "baseUrl": "http://127.0.0.1:11434/v1",
            "apiKey": "private-profile-token",
            "models": [{"id": self.model, "contextWindow": 8192}],
        }}}
        self.profile_file.write_text(json.dumps(self.profile_data))
        self.inventory = {"models": [{"name": self.model, "digest": "sha256:first",
                                      "size": 100, "modified_at": "2026-12-18T00:00:00Z"}]}
        self.calls = []
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.dict(os.environ, {"PI_CODING_AGENT_DIR": str(self.profile)}))
        self.pi_list = stack.enter_context(patch.object(model_catalog.subprocess, "run", return_value=SimpleNamespace(
            returncode=0, stdout=f"provider model context\nollama {self.model} 8192\n", stderr="")))
        self.urlopen = stack.enter_context(patch.object(model_catalog, "_open_catalog",
                                           side_effect=lambda *_a, **_k: io.StringIO(json.dumps(self.inventory))))
        self.invoke = stack.enter_context(patch.object(model_catalog, "run_pi", side_effect=self.success))

    def success(self, role, *_args, **kwargs):
        self.calls.append(kwargs)
        choice = model_selection.load_project(kwargs["cwd"])
        self.assertEqual(choice["phases"][kwargs["phase_name"]],
                         {"provider": "ollama", "model": self.model})
        self.assertTrue(kwargs["isolated"])
        if role == "worker":
            (kwargs["cwd"] / "model-tool-proof.txt").write_text("SIESTA_TOOL_READY\n")
            return "Completed the requested native action."
        return "SIESTA_MODEL_READY"

    def check(self, **kwargs):
        return model_catalog.check_compatibility(self.factory, model=self.model, **kwargs)

    def row(self):
        return next(row for row in model_catalog.catalog(self.factory)["models"]
                    if row["id"] == self.model)

    def test_unchanged_complete_check_is_validated_and_cleans_temporary_files(self):
        result = self.check()
        self.assertEqual(result["status"], "compatible")
        self.assertTrue(result["text"])
        self.assertTrue(result["tools"])
        self.assertTrue(self.row()["validated"])
        self.assertEqual(len(self.calls), 2)
        self.assertTrue(all(not call["cwd"].exists() for call in self.calls))

    def test_replaced_installed_model_requires_a_new_check(self):
        self.assertEqual(self.check()["status"], "compatible")
        self.assertTrue(self.row()["validated"])
        self.inventory["models"][0]["digest"] = "sha256:replacement"
        self.assertFalse(self.row()["validated"], "Same tag with different weights is untested")

    def test_profile_changed_during_check_cannot_validate_the_new_profile(self):
        def changed(role, *args, **kwargs):
            answer = self.success(role, *args, **kwargs)
            self.profile_data["providers"]["ollama"]["models"][0]["contextWindow"] = 16384
            self.profile_file.write_text(json.dumps(self.profile_data))
            return answer
        self.invoke.side_effect = changed
        result = self.check()
        self.assertNotEqual(result["status"], "compatible")
        self.assertFalse(self.row()["validated"])

    def test_model_replaced_during_check_cannot_be_certified(self):
        def changed(role, *args, **kwargs):
            answer = self.success(role, *args, **kwargs)
            self.inventory["models"][0]["digest"] = "sha256:replacement"
            return answer
        self.invoke.side_effect = changed
        result = self.check()
        self.assertNotEqual(result["status"], "compatible")
        self.assertFalse(self.row()["validated"])

    def test_text_only_check_does_not_claim_worker_tool_validation(self):
        result = self.check(tools=False)
        self.assertEqual(result["status"], "compatible")
        self.assertTrue(result["text"])
        self.assertIsNone(result["tools"])
        self.assertFalse(self.row()["validated"], "No native tool check was performed")
        self.invoke.assert_called_once()

    def test_readiness_marker_must_be_the_actual_response_not_a_substring(self):
        for response in ("NOT SIESTA_MODEL_READY", "Example: SIESTA_MODEL_READY",
                         "```\nSIESTA_MODEL_READY\n```"):
            with self.subTest(response=response):
                self.invoke.side_effect = None
                self.invoke.return_value = response
                result = self.check(tools=False)
                self.assertEqual(result["status"], "incompatible")
                self.assertFalse(result["text"])
                self.assertFalse(self.row()["validated"])

    def test_malformed_saved_validation_is_unvalidated_instead_of_crashing(self):
        path = self.factory / ".runtime/model-validations.json"
        path.parent.mkdir()
        for value in (None, [], "passed", 1):
            with self.subTest(value=value):
                path.write_text(json.dumps({self.model: value}))
                self.assertFalse(self.row()["validated"])

    def test_nonboolean_saved_pass_flags_cannot_prove_compatibility(self):
        self.check()
        path = self.factory / ".runtime/model-validations.json"
        original = json.loads(path.read_text())
        for key in ("compatible", "text", "tools"):
            with self.subTest(key=key):
                value = json.loads(json.dumps(original))
                value[self.model][key] = "false"
                path.write_text(json.dumps(value))
                self.assertFalse(self.row()["validated"])

    def test_malformed_ollama_response_reports_unavailability(self):
        for value in (None, [], "not a catalog", 17):
            with self.subTest(value=value):
                self.inventory = value
                result = model_catalog.catalog(self.factory)
                self.assertFalse(result["ollama_available"])
                self.assertTrue(result["errors"])
                self.assertFalse(result["models"][0]["validated"])

    def test_private_profile_credentials_are_not_exposed_by_catalog_or_check(self):
        result = self.check()
        serialized = json.dumps({"catalog": model_catalog.catalog(self.factory), "check": result})
        self.assertNotIn("private-profile-token", serialized)
        self.assertNotIn("apiKey", serialized)

    def test_missing_required_evidence_fields_cannot_crash_or_approve(self):
        self.check()
        path = self.factory / ".runtime/model-validations.json"
        original = json.loads(path.read_text())
        for key in ("version", "compatible", "text", "tools", "profile", "revision"):
            with self.subTest(key=key):
                value = json.loads(json.dumps(original))
                value[self.model].pop(key)
                path.write_text(json.dumps(value))
                self.assertFalse(self.row()["validated"])

    def test_successful_file_write_cannot_override_failed_pi_turn(self):
        def failed_worker(role, *args, **kwargs):
            answer = self.success(role, *args, **kwargs)
            # run_pi returns an empty answer after a timeout or nonzero exit,
            # even when the process had already written a partial artifact.
            return "" if role == "worker" else answer
        self.invoke.side_effect = failed_worker
        result = self.check()
        self.assertEqual(result["status"], "incompatible")
        self.assertFalse(result["tools"])
        self.assertFalse(self.row()["validated"])

    def test_missing_model_revision_cannot_certify_an_unknown_installation(self):
        for digest in (None, "", [], {}):
            with self.subTest(digest=digest):
                self.inventory["models"][0]["digest"] = digest
                result = self.check()
                self.assertNotEqual(result["status"], "compatible")
                self.assertFalse(self.row()["validated"])

    def test_changed_profile_authentication_invalidates_previous_evidence(self):
        self.assertEqual(self.check()["status"], "compatible")
        (self.profile / "auth.json").write_text(json.dumps({"ollama": {
            "type": "api_key", "key": "changed-private-credential"}}))
        row = self.row()
        self.assertFalse(row["validated"])
        self.assertNotIn("changed-private-credential", json.dumps(row))

    def test_tool_proof_cannot_be_a_link_to_preexisting_content(self):
        external = self.root / "preexisting-proof.txt"
        external.write_text("SIESTA_TOOL_READY\n")
        def symlink_worker(role, *args, **kwargs):
            if role == "worker":
                (kwargs["cwd"] / "model-tool-proof.txt").symlink_to(external)
                return "Completed."
            return self.success(role, *args, **kwargs)
        self.invoke.side_effect = symlink_worker
        result = self.check()
        self.assertEqual(result["status"], "incompatible")
        self.assertFalse(result["tools"])
        self.assertFalse(self.row()["validated"])

    def test_inventory_uses_the_ollama_daemon_selected_by_pi_profile(self):
        self.profile_data["providers"]["ollama"]["baseUrl"] = "http://localhost:22435/v1"
        self.profile_file.write_text(json.dumps(self.profile_data))
        row = self.row()
        self.assertTrue(row["installed"])
        self.assertIsNone(row["preparation"])
        self.urlopen.assert_called_once()
        request = self.urlopen.call_args.args[0]
        self.assertEqual(getattr(request, "full_url", request), "http://localhost:22435/api/tags")

    def test_unresolved_profile_never_queries_an_unrelated_default_daemon(self):
        for base_url in (None, "SIESTA_UNKNOWN_OLLAMA_ENDPOINT", "!echo http://localhost:22435/v1"):
            with self.subTest(base_url=base_url):
                self.profile_data["providers"]["ollama"]["baseUrl"] = base_url
                self.profile_file.write_text(json.dumps(self.profile_data))
                self.urlopen.reset_mock()
                result = model_catalog.catalog(self.factory)
                row = next(row for row in result["models"] if row["id"] == self.model)
                self.assertIsNotNone(row["preparation"])
                self.assertFalse(result["ollama_available"])
                self.assertTrue(result["errors"])
                self.urlopen.assert_not_called()

    def test_malformed_profile_never_queries_an_unrelated_default_daemon(self):
        self.profile_file.write_text('{"providers":')
        result = model_catalog.catalog(self.factory)
        row = next(row for row in result["models"] if row["id"] == self.model)
        self.assertIsNotNone(row["preparation"])
        self.assertFalse(result["ollama_available"])
        self.assertTrue(result["errors"])
        self.urlopen.assert_not_called()

    def test_static_or_environment_credentials_only_reach_the_selected_server(self):
        for use_environment in (False, True):
            with self.subTest(environment=use_environment):
                token = "only-for-selected-ollama-server"
                provider = self.profile_data["providers"]["ollama"]
                provider["baseUrl"] = "http://localhost:22435/v1"
                provider["apiKey"] = "$SIESTA_TEST_CATALOG_KEY" if use_environment else token
                provider["headers"] = {"X-Test-Account": "private-account"}
                self.profile_file.write_text(json.dumps(self.profile_data))
                with patch.dict(os.environ, {"SIESTA_TEST_CATALOG_KEY": token}):
                    result = model_catalog.catalog(self.factory)
                request = self.urlopen.call_args.args[0]
                self.assertEqual(getattr(request, "full_url", request), "http://localhost:22435/api/tags")
                self.assertEqual(request.get_header("Authorization"), f"Bearer {token}")
                self.assertEqual(request.get_header("X-test-account"), "private-account")
                serialized = json.dumps(result)
                self.assertNotIn(token, serialized)
                self.assertNotIn("private-account", serialized)

    def test_missing_credential_environment_requires_preparation(self):
        self.profile_data["providers"]["ollama"]["apiKey"] = "$SIESTA_TEST_MISSING_CATALOG_KEY"
        self.profile_file.write_text(json.dumps(self.profile_data))
        with patch.dict(os.environ, {}, clear=True):
            os.environ["PI_CODING_AGENT_DIR"] = str(self.profile)
            result = model_catalog.catalog(self.factory)
        row = next(row for row in result["models"] if row["id"] == self.model)
        self.assertIsNotNone(row["preparation"])
        self.assertFalse(result["ollama_available"])
        self.assertTrue(result["errors"])
        self.urlopen.assert_not_called()

    def test_credential_commands_require_preparation_without_executing_on_catalog_read(self):
        self.profile_data["providers"]["ollama"]["apiKey"] = "!printf secret"
        self.profile_file.write_text(json.dumps(self.profile_data))
        result = model_catalog.catalog(self.factory)
        row = next(row for row in result["models"] if row["id"] == self.model)
        self.assertIsNotNone(row["preparation"])
        self.assertFalse(result["ollama_available"])
        self.urlopen.assert_not_called()
        self.assertNotIn("!printf secret", json.dumps(result))

    def test_installed_cloud_tag_is_cloud_without_optional_remote_host_metadata(self):
        self.model = "checked-model:cloud"
        self.inventory["models"][0]["name"] = self.model
        row = self.row()
        self.assertTrue(row["installed"])
        self.assertEqual(row["origin"], "cloud")

    def test_direct_cloud_catalog_is_advertised_and_available_not_locally_installed(self):
        self.profile_data["providers"]["ollama"]["baseUrl"] = "https://ollama.com/v1"
        self.profile_file.write_text(json.dumps(self.profile_data))
        row = self.row()
        request = self.urlopen.call_args.args[0]
        self.assertEqual(getattr(request, "full_url", request), "https://ollama.com/api/tags")
        self.assertEqual(row["origin"], "cloud")
        self.assertTrue(row["advertised"])
        self.assertTrue(row["available"])
        self.assertFalse(row["installed"])

    def test_model_specific_endpoint_is_used_or_left_explicitly_unprepared(self):
        # Pi's modelFromJson gives definition.baseUrl precedence over provider.baseUrl.
        self.profile_data["providers"]["ollama"]["models"][0]["baseUrl"] = "http://localhost:33456/v1"
        self.profile_file.write_text(json.dumps(self.profile_data))
        row = self.row()
        if row["preparation"] is not None:
            self.assertEqual(self.check()["status"], "needs_setup")
            self.invoke.assert_not_called()
        else:
            request = self.urlopen.call_args.args[0]
            self.assertEqual(getattr(request, "full_url", request), "http://localhost:33456/api/tags")

    def test_stored_auth_key_remains_literal_instead_of_resolving_environment(self):
        # Pi uses stored credential.key directly; only models.json config strings expand.
        key = "token-$SIESTA_TEST_SECRET_SUFFIX"
        (self.profile / "auth.json").write_text(json.dumps({"ollama": {"type": "api_key", "key": key}}))
        with patch.dict(os.environ, {"SIESTA_TEST_SECRET_SUFFIX": "unexpected-replacement"}):
            row = self.row()
        self.assertIsNone(row["preparation"])
        request = self.urlopen.call_args.args[0]
        self.assertEqual(request.get_header("Authorization"), f"Bearer {key}")
        self.assertNotIn(key, json.dumps(row))

    def test_unknown_provider_endpoint_stays_unprepared_without_default_probe(self):
        for profile in (None, {"providers": {}}):
            with self.subTest(profile=profile):
                if profile is None:
                    self.profile_file.unlink()
                else:
                    self.profile_file.write_text(json.dumps(profile))
                self.urlopen.reset_mock()
                result = model_catalog.catalog(self.factory)
                row = next(row for row in result["models"] if row["id"] == self.model)
                self.assertIsNotNone(row["preparation"])
                self.assertFalse(result["ollama_available"])
                self.assertTrue(result["errors"])
                self.urlopen.assert_not_called()

    def test_pi_catalog_disables_extensions_as_compatibility_invocations_do(self):
        self.row()
        command = self.pi_list.call_args.args[0]
        self.assertIn("--offline", command)
        self.assertIn("--no-extensions", command)


if __name__ == "__main__":
    unittest.main()
