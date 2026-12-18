"""Real HTTP discovery keeps credentials on the configured Ollama endpoint."""
import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from pipeline import model_catalog, ollama_profile


class OllamaProfileTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.profile = Path(temporary.name)
        self.provider = {'baseUrl': 'http://localhost:22435/v1', 'apiKey': 'profile-key'}
        self.write_profile()

    def write_profile(self):
        (self.profile / 'models.json').write_text(json.dumps({'providers': {'ollama': self.provider}}))

    def server(self, handler):
        server = ThreadingHTTPServer(('127.0.0.1', 0), handler)
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': .01}, daemon=True)
        thread.start()
        def stop():
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)
        self.addCleanup(stop)
        return f'http://127.0.0.1:{server.server_port}'

    def test_real_http_uses_selected_endpoint_and_server_credentials(self):
        seen = []
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append((self.path, self.headers.get('Authorization')))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"models":[{"name":"fixture:latest","digest":"fixture-version"}]}')
            def log_message(self, *_):
                pass
        self.provider['baseUrl'] = self.server(Handler) + '/v1'
        self.write_profile()
        with patch.object(model_catalog, '_profile_path', return_value=self.profile):
            models, error = model_catalog._installed_models()
        self.assertIsNone(error)
        self.assertEqual(list(models), ['fixture:latest'])
        self.assertEqual(seen, [('/api/tags', 'Bearer profile-key')])

    def test_redirect_does_not_forward_credentials_or_use_another_inventory(self):
        seen = []
        target = [None]
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append((self.server.server_port, self.path))
                self.send_response(302)
                self.send_header('Location', target[0] + '/stolen')
                self.end_headers()
            def log_message(self, *_):
                pass
        target[0] = self.server(Handler)
        self.provider['baseUrl'] = self.server(Handler) + '/v1'
        self.write_profile()
        with patch.object(model_catalog, '_profile_path', return_value=self.profile):
            models, error = model_catalog._installed_models()
        self.assertEqual(models, {})
        self.assertIn('HTTPError', error)
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0][1], '/api/tags')
        self.assertNotIn('profile-key', error)

    def test_stored_api_key_takes_precedence_over_provider_key(self):
        (self.profile / 'auth.json').write_text(json.dumps({'ollama': {'type': 'api_key', 'key': 'stored-key'}}))
        request = ollama_profile.request(self.profile)
        self.assertEqual(request.get_header('Authorization'), 'Bearer stored-key')

    def test_environment_key_changes_invalidate_profile_identity(self):
        self.provider['apiKey'] = '${SIESTA_CATALOG_TEST_KEY}'
        self.write_profile()
        with patch.object(model_catalog, '_profile_path', return_value=self.profile):
            with patch.dict(os.environ, {'SIESTA_CATALOG_TEST_KEY': 'first-key'}):
                first = model_catalog._profile_digest()
            with patch.dict(os.environ, {'SIESTA_CATALOG_TEST_KEY': 'second-key'}):
                second = model_catalog._profile_digest()
        self.assertIsNotNone(first)
        self.assertNotEqual(first, second)
        self.assertNotIn('first-key', first)

    def test_header_templates_match_pi_environment_and_literal_escapes(self):
        self.provider['headers'] = {'X-Account': 'account-${SIESTA_CATALOG_TEST_KEY}-$$-$!'}
        self.write_profile()
        with patch.dict(os.environ, {'SIESTA_CATALOG_TEST_KEY': 'example'}):
            request = ollama_profile.request(self.profile)
        self.assertEqual(request.get_header('X-account'), 'account-example-$-!')

    def test_invalid_endpoint_cannot_smuggle_credentials_or_queries(self):
        for url in ('ftp://localhost/v1', 'http://user:secret@localhost/v1',
                    'http://localhost/v1?token=secret', 'http://localhost:90000/v1',
                    'http://localhost/custom-api', 'http://localhost/v1#fragment'):
            with self.subTest(url=url):
                self.provider['baseUrl'] = url
                self.write_profile()
                with self.assertRaises(ollama_profile.ProfileError) as caught:
                    ollama_profile.request(self.profile)
                self.assertNotIn('secret', str(caught.exception))


if __name__ == '__main__':
    unittest.main()
