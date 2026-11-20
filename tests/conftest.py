"""Keep offline tests independent of the developer's app settings and keyring."""

import os
import sys
from types import SimpleNamespace

import pytest
import streamlit as st


@pytest.fixture(autouse=True)
def isolate_meal_settings(monkeypatch):
    for name in list(os.environ):
        if name.startswith("MEAL_"):
            monkeypatch.delenv(name)
    monkeypatch.setattr(st, "secrets", {})
    monkeypatch.setitem(sys.modules, "keyring", SimpleNamespace(get_password=lambda *_: None))
