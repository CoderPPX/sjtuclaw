"""Explicit proxy routes are thread-safe and preserve process configuration."""
import os
from concurrent.futures import ThreadPoolExecutor
import unittest
from unittest.mock import patch
from agent.providers.ProxyEnvironment import proxyRoutes, httpRequestOptions, httpClientOptions


class LlmProxyEnvironmentTest(unittest.TestCase):
    def test_unsupported_socks_proxy_is_ignored_without_mutation(self):
        proxy = 'socks://127.0.0.1:7897/'
        with patch.dict(os.environ, {'ALL_PROXY':proxy}, clear=True), patch('agent.providers.ProxyEnvironment.find_spec', return_value=None):
            with self.assertWarnsRegex(RuntimeWarning, 'Ignoring unsupported socks'):
                routes = proxyRoutes()
            self.assertIsNone(routes['all://'])
            self.assertEqual(os.environ['ALL_PROXY'], proxy)

    def test_parallel_normalization_never_changes_peer_environment(self):
        proxy = 'socks://127.0.0.1:7897/'
        with patch.dict(os.environ, {'all_proxy':proxy}, clear=True), patch('agent.providers.ProxyEnvironment.find_spec', return_value=object()):
            with ThreadPoolExecutor(max_workers=4) as pool:
                results = list(pool.map(lambda _: (proxyRoutes()['all://'], os.environ['all_proxy']), range(20)))
            self.assertTrue(all(value == ('socks5://127.0.0.1:7897/', proxy) for value in results))

    def test_http_proxy_and_bypass_are_preserved(self):
        with patch.dict(os.environ, {'HTTPS_PROXY':'http://127.0.0.1:7897','NO_PROXY':'localhost,.example.test'}, clear=True):
            self.assertEqual(httpRequestOptions('https://other.test')['proxy'], 'http://127.0.0.1:7897')
            self.assertIsNone(httpRequestOptions('https://localhost')['proxy'])
            self.assertIsNone(httpRequestOptions('https://api.example.test')['proxy'])
            self.assertFalse(httpRequestOptions('https://other.test')['trust_env'])

    def test_explicit_mock_transport_never_uses_environment_mounts(self):
        self.assertEqual(httpClientOptions(transport=object()), {'trust_env':False})
