"""No test may reach a model API: pytest-socket allows only localhost connections."""

import socket

import pytest
from pytest_socket import SocketConnectBlockedError

# pytest-socket also warns on every blocked connect; here the block is the expected outcome.
pytestmark = pytest.mark.filterwarnings("ignore:A test tried to use socket:UserWarning")


def test_connecting_to_the_gemini_api_is_blocked() -> None:
    with pytest.raises(SocketConnectBlockedError):
        socket.create_connection(("generativelanguage.googleapis.com", 443), timeout=1)


def test_connecting_to_a_public_ip_is_blocked() -> None:
    with pytest.raises(SocketConnectBlockedError):
        socket.create_connection(("8.8.8.8", 443), timeout=1)
