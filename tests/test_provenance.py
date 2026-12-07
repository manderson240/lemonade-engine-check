"""Every result row must name the engine build that served it, including system-managed engines."""

import unittest

from enginecheck.run import _provenance

SYSTEM_INFO = {
    "recipes": {
        "flm": {"backends": {"npu": {"state": "installed", "version": "v1.0.14"}}},
        "llamacpp": {
            "backends": {
                "vulkan": {"state": "installed", "version": "b12973"},
                "cpu": {"state": "installed", "version": "b12973"},
            }
        },
    }
}


class FakeClient:
    def __init__(self, loaded):
        self.loaded = loaded

    def health(self):
        return {"version": "2026.50.3", "all_models_loaded": [self.loaded]}

    def get_json(self, path):
        assert path == "/api/v1/system-info"
        return SYSTEM_INFO


class Provenance(unittest.TestCase):
    def test_system_flm_launched_by_name_gets_lemonades_reported_version(self):
        # flm.prefer_system=true: Lemonade launches plain "flm", so no path names the build.
        loaded = {
            "model_name": "qwen3-4b-FLM",
            "recipe": "flm",
            "device": "npu",
            "launch_command": ["flm", "serve", "qwen3:4b"],
        }
        self.assertEqual(_provenance(FakeClient(loaded), "qwen3-4b-FLM")["engine_build"], "v1.0.14")

    def test_ambiguous_recipe_is_not_guessed(self):
        # Two llama.cpp backends installed and no path: the build is unknown, not the first one.
        loaded = {
            "model_name": "m",
            "recipe": "llamacpp",
            "device": "gpu",
            "launch_command": ["llama-server", "-m", "x.gguf"],
        }
        self.assertIsNone(_provenance(FakeClient(loaded), "m")["engine_build"])


if __name__ == "__main__":
    unittest.main()
