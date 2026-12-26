"""Offline regression tests: python3 -m unittest discover -s tests."""
import io
import json
import os
import sys
import unittest
import urllib.error
import urllib.request
from unittest.mock import mock_open, patch

from scripts import render

TAG = "v0.5.0"
API = "https://api.github.com/repos/croviatrust/causari/releases/latest"
ASSET = f"https://github.com/croviatrust/causari/releases/download/{TAG}/SHA256SUMS.txt"
FAKE = "UNIT-TEST-ONLY-FAKE-TOKEN"


def fixture(prefix):
    return "".join(
        f"{str(n + 1) * 64}  {prefix}-{TAG}-{target}.tar.gz\n"
        for n, target in enumerate(render.TARGETS.values())
    ).encode()


def run_render(token=None, explicit=False, prefix="causari", error=None):
    seen = []

    def urlopen(req, timeout=60):
        seen.append(req)
        if req.full_url == API:
            if error:
                raise urllib.error.HTTPError(API, error, "rate limited", None, None)
            return io.BytesIO(json.dumps({"tag_name": TAG}).encode())
        assert req.full_url == ASSET
        return io.BytesIO(fixture(prefix))

    opened = mock_open()
    with patch.dict(os.environ, {"GITHUB_TOKEN": token} if token else {}, clear=True), \
         patch.object(sys, "argv", ["render.py"] + ([TAG] if explicit else [])), \
         patch.object(urllib.request, "urlopen", side_effect=urlopen), \
         patch("builtins.open", opened), patch("sys.stdout", new_callable=io.StringIO) as stdout:
        try:
            rc = render.main()
        except urllib.error.HTTPError as exc:
            return seen, opened, stdout.getvalue(), exc.code
        return seen, opened, stdout.getvalue(), rc


def formula(opened):
    return "".join(call.args[0] for call in opened().write.call_args_list)


class RenderTests(unittest.TestCase):
    def test_candidate_requests_and_scope(self):
        requests, opened, stdout, rc = run_render(token=FAKE)
        self.assertEqual(rc, 0)
        self.assertEqual([r.full_url for r in requests], [API, ASSET])
        self.assertEqual(requests[0].get_header("Authorization"), f"Bearer {FAKE}")
        self.assertIsNone(requests[1].get_header("Authorization"))
        self.assertNotIn(FAKE, stdout)
        self.assertNotIn(FAKE, formula(opened))

    def test_redirect(self):
        requests, _, _, _ = run_render(token=FAKE)
        next_req = urllib.request.HTTPRedirectHandler().redirect_request(
            requests[0], None, 302, "Found", {}, "https://example.invalid"
        )
        self.assertIsNone(next_req.get_header("Authorization"))

    def test_anonymous_unchanged(self):
        requests, opened, _, rc = run_render()
        self.assertEqual(rc, 0)
        self.assertIsNone(requests[0].get_header("Authorization"))
        self.assertIn('bin.install "causari", "re"', formula(opened))
        for target in render.TARGETS.values():
            self.assertIn(f"causari-{TAG}-{target}.tar.gz", formula(opened))

    def test_authenticated_output_unchanged(self):
        _, anonymous, _, _ = run_render()
        _, authenticated, _, _ = run_render(token=FAKE)
        self.assertEqual(formula(anonymous), formula(authenticated))

    def test_explicit_tag_no_api_no_auth(self):
        requests, _, _, rc = run_render(token=FAKE, explicit=True)
        self.assertEqual(rc, 0)
        self.assertEqual([r.full_url for r in requests], [ASSET])
        self.assertIsNone(requests[0].get_header("Authorization"))

    def test_failed_auth_no_fallback_or_write(self):
        for error in (401, 403, 429):
            with self.subTest(error=error):
                requests, opened, stdout, rc = run_render(token=FAKE, error=error)
                self.assertEqual(rc, error)
                self.assertEqual(len(requests), 1)
                opened.assert_not_called()
                self.assertNotIn(FAKE, stdout)

    def test_legacy_render_unchanged(self):
        _, old, _, _ = run_render(prefix="re")
        _, authenticated, _, _ = run_render(token=FAKE, prefix="re")
        self.assertEqual(formula(old), formula(authenticated))
        self.assertIn('bin.install_symlink bin/"re" => "causari"', formula(authenticated))


if __name__ == "__main__":
    unittest.main()
