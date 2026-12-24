import pytest


@pytest.fixture
def prices():
    return {"tariffs": [{"from": "2025-01-01"}]}
