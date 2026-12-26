from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).parents[1] / "app.py")


def run(choice=None):
    at = AppTest.from_file(APP, default_timeout=60).run()
    if choice:
        at.sidebar.radio[0].set_value(choice).run()
    assert not at.exception
    return at


def test_real_example_shows_a_loss():
    assert "Lost money" in run().main.error[0].value


def test_simulated_example_shows_a_win():
    assert "Made money" in run("Clear win, simulated").main.success[0].value


def test_upload_waits_for_a_file():
    assert "Upload a file" in run("Upload my file").main.info[0].value


def test_cost_above_price_is_explained():
    at = run()
    at.sidebar.number_input[0].set_value(1000.0).run()
    assert not at.exception and "does not cover" in at.main.error[0].value


@pytest.mark.parametrize("margin", [.20, .40])
def test_real_example_does_not_depend_on_the_assumed_margin(margin):
    at = run()
    cost = at.sidebar.number_input[0]
    cost.set_value(round(cost.value / .7 * (1 - margin), 2)).run()
    assert "Lost money" in at.main.error[0].value
