"""Explicit nested tool inputs; malformed model output must not become a silent no-op."""
from typing import Literal
from pydantic import AliasChoices, BaseModel, ConfigDict, Field


class GoalInput(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    text: str = Field(min_length=1, validation_alias=AliasChoices('text', 'goal'))
    vulnclass: str = ''


class ConstraintInput(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    type: Literal['deny', 'allow'] = 'deny'
    text: str = Field(min_length=1, validation_alias=AliasChoices('text', 'value'))
    reason: str = Field(default='', validation_alias=AliasChoices('reason', 'description'))


class TodoInput(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    content: str = Field(min_length=1, validation_alias=AliasChoices('content', 'step'))
    status: Literal['pending', 'in_progress', 'completed'] = 'pending'
