"""
Sofi Configuration Module
Contains educational constitution and personality definitions
"""

from .educational_constitution import EDUCATIONAL_CONSTITUTION
from .personality import SOFI_PERSONALITY, get_session_opening, get_session_closing

__all__ = [
    'EDUCATIONAL_CONSTITUTION',
    'SOFI_PERSONALITY',
    'get_session_opening',
    'get_session_closing'
]
