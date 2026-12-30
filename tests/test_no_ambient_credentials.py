"""No test starts with a model credential, and importing the evaluation libraries brings none back."""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

CREDENTIALS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN")
IMPORTS_IT_AND_TELLS = """
import dotenv
dotenv.load_dotenv = lambda *_a, **_k: print("a .env was loaded")
import litellm
"""


@pytest.mark.parametrize("name", CREDENTIALS)
def test_no_test_starts_with_a_model_credential(name: str) -> None:
    assert name not in os.environ


def test_the_evaluation_libraries_load_no_env_file_of_a_folder_above() -> None:
    pytest.importorskip("litellm")

    told = subprocess.run(
        [sys.executable, "-c", IMPORTS_IT_AND_TELLS], capture_output=True, text=True, check=True
    )

    assert "a .env was loaded" not in told.stdout
