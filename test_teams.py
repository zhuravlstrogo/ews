"""Offline tests: no credentials, browser sign-in or Microsoft network calls."""

import argparse
import io
import os
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from teams import chats as teams
from teams import check as cli


def message(day, **extra):
    return {
        "messageType": "message", "createdDateTime": f"2026-01-{day:02d}T12:00:00Z",
        "body": {"contentType": "text", "content": "offline fixture"}, **extra,
    }


class TeamsTests(unittest.TestCase):
    def test_defaults_allow_organization_selection_and_read_only(self):
        with patch.dict(os.environ, {}, clear=True):
            cfg = teams.TeamsConfig.from_env()
        self.assertEqual(cfg.tenant, "organizations")
        self.assertEqual(cfg.scopes, ["User.Read", "Chat.Read"])
        self.assertFalse(cfg.client_id)

    def test_tenant_restriction_does_not_claim_client_id_is_required(self):
        text = teams.diagnose({"error": "invalid_grant", "error_description": "AADSTS500022: denied"})
        self.assertIn("tenant restrictions", text)
        self.assertNotIn("нужен Client ID от ИТ", text)

    def test_collection_follows_next_link_without_reusing_query(self):
        with patch.object(teams, "graph_get", side_effect=[
            {"value": [1], "@odata.nextLink": "https://graph.microsoft.com/v1.0/chats?next=2"},
            {"value": [2]},
        ]) as get:
            self.assertEqual(list(teams.iter_graph_collection("token", "/chats", **{"$top": 1})), [1, 2])
        self.assertEqual(get.call_args_list[1].kwargs, {})

    def test_list_chats_uses_server_order_and_maximum_page_size(self):
        with patch.object(teams, "graph_get", return_value={"value": [{"id": "1"}]}) as get:
            teams.list_chats("token", top=1)
        self.assertEqual(get.call_args.kwargs["$top"], 50)
        self.assertEqual(get.call_args.kwargs["$orderby"], "lastMessagePreview/createdDateTime desc")

    def test_latest_searches_later_chat_and_message_pages(self):
        first_page = [{"id": f"c{i}", "topic": f"Chat {i}"} for i in range(16)]
        second_page = [{"id": "c16", "topic": "Chat 16"}]
        calls = []

        def get(_token, path, **params):
            calls.append((path, params))
            if path == "/me":
                return {"id": "me", "userPrincipalName": "fixture@example.invalid"}
            if path == "/me/chats":
                return {"value": first_page, "@odata.nextLink": "https://graph.microsoft.com/v1.0/chats?page=2"}
            if path == "https://graph.microsoft.com/v1.0/chats?page=2":
                return {"value": second_page}
            if path == "/chats/c0/messages":
                return {"value": [message(9, messageType="systemEventMessage"),
                                   message(8, deletedDateTime="2026-01-08T13:00:00Z")],
                        "@odata.nextLink": "https://graph.microsoft.com/v1.0/chats/c0/messages?page=2"}
            if path == "https://graph.microsoft.com/v1.0/chats/c0/messages?page=2":
                return {"value": [message(1)]}
            return {"value": [message(3 if path == "/chats/c16/messages" else 2)]}

        with patch.object(teams, "graph_get", side_effect=get):
            result = teams.last_message("token")
        self.assertEqual(result["chat"], "Chat 16")
        self.assertEqual(result["at"], "2026-01-03T12:00:00Z")
        self.assertTrue(any("messages?page=2" in path for path, _ in calls))
        for path, params in calls:
            if path.startswith("/chats/") and path.endswith("/messages"):
                self.assertEqual(params["$orderby"], "createdDateTime desc")

    def test_request_never_sends_token_to_another_host(self):
        request = Mock()
        with patch.dict(sys.modules, {"requests": SimpleNamespace(request=request)}):
            for url in ("https://example.invalid/v1.0/chats", "//example.invalid/v1.0/me",
                        "https://graph.microsoft.com@example.invalid/v1.0/me"):
                with self.assertRaises(teams.TeamsError):
                    teams._request("GET", "token", url)
        request.assert_not_called()

    def test_request_does_not_follow_redirects(self):
        request = Mock(return_value=SimpleNamespace(status_code=302))
        with patch.dict(sys.modules, {"requests": SimpleNamespace(request=request)}):
            with self.assertRaises(teams.TeamsError):
                teams.graph_get("token", "/me")
        self.assertFalse(request.call_args.kwargs["allow_redirects"])

    def test_html_body(self):
        self.assertEqual(teams.message_text({"body": {"contentType": "html",
                         "content": "<p>Hello &amp; goodbye</p>"}}), "Hello & goodbye")

    def test_powershell_command_has_no_client_id_or_password(self):
        args = argparse.Namespace(send=None, chats=False, pwsh="/some/pwsh", login_hint=None,
                                  chat_id="chat-id", device_code=False, signin_only=True)
        cfg = teams.TeamsConfig("organizations", "", ["User.Read", "Chat.Read"])
        with patch.dict(os.environ, {"FROM_EMAIL": "fixture@example.invalid",
                                    "TEAMS_LOGIN_HINT": "", "SMTP_PASSWORD": "not-a-real-password"}):
            command = cli.powershell_command(args, cfg)
        self.assertIn("fixture@example.invalid", command)
        self.assertIn("-SignInOnly", command)
        self.assertNotIn("not-a-real-password", command)
        self.assertNotIn("-ClientId", command)

    def test_auto_backend_selects_powershell_and_filters_mail_passwords(self):
        cfg = teams.TeamsConfig("organizations", "", ["User.Read", "Chat.Read"])
        with patch.object(sys, "argv", ["teams_check.py", "--signin-only"]), \
                patch.object(teams, "load_env"), patch.object(teams.TeamsConfig, "from_env", return_value=cfg), \
                patch.object(cli.shutil, "which", return_value="/some/pwsh"), \
                patch.object(cli.subprocess, "run", return_value=SimpleNamespace(returncode=0)) as run, \
                patch.dict(os.environ, {"SMTP_PASSWORD": "not-real", "EWS_PASSWORD": "not-real"}):
            self.assertEqual(cli.main(), 0)
        self.assertNotIn("SMTP_PASSWORD", run.call_args.kwargs["env"])
        self.assertNotIn("EWS_PASSWORD", run.call_args.kwargs["env"])

    def test_missing_powershell_reports_setup_not_missing_client_id(self):
        cfg = teams.TeamsConfig("organizations", "", ["User.Read", "Chat.Read"])
        with patch.object(sys, "argv", ["teams_check.py"]), patch.object(teams, "load_env"), \
                patch.object(teams.TeamsConfig, "from_env", return_value=cfg), \
                patch.object(cli.shutil, "which", return_value=None), \
                patch.object(sys, "stderr", new_callable=io.StringIO) as stderr:
            self.assertEqual(cli.main(), 1)
        self.assertIn("PowerShell не установлен", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
