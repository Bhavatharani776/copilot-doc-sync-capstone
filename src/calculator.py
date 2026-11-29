"""Basic calculation utilities."""


def add(left: int, right: int) -> int:
    """Return the sum of two integers.

    Args:
        left: The first integer.
        right: The second integer.

    Returns:
        The sum of ``left`` and ``right``.
    """
    return left + right


def divide(numerator: float, denominator: float) -> float:
    """Divide a numerator by a non-zero denominator.

    Raises:
        ValueError: When ``denominator`` is zero.
    """
    if denominator == 0:
        raise ValueError("denominator must not be zero")
    return numerator / denominator


class Calculator:
    """Provide commonly used calculator operations."""

    def multiply(self, left: float, right: float) -> float:
        """Return the product of two numbers."""
        return left * right
