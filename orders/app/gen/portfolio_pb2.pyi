from google.protobuf.internal import enum_type_wrapper as _enum_type_wrapper
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from typing import ClassVar as _ClassVar, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class Side(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    SIDE_UNSPECIFIED: _ClassVar[Side]
    BUY: _ClassVar[Side]
    SELL: _ClassVar[Side]

class Outcome(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    OUTCOME_UNSPECIFIED: _ClassVar[Outcome]
    APPLIED: _ClassVar[Outcome]
    REJECTED_INSUFFICIENT_CASH: _ClassVar[Outcome]
    REJECTED_INSUFFICIENT_QUANTITY: _ClassVar[Outcome]
    REJECTED_NO_PORTFOLIO: _ClassVar[Outcome]
SIDE_UNSPECIFIED: Side
BUY: Side
SELL: Side
OUTCOME_UNSPECIFIED: Outcome
APPLIED: Outcome
REJECTED_INSUFFICIENT_CASH: Outcome
REJECTED_INSUFFICIENT_QUANTITY: Outcome
REJECTED_NO_PORTFOLIO: Outcome

class ApplyOrderRequest(_message.Message):
    __slots__ = ("order_id", "user_email", "symbol", "side", "quantity", "price_cents", "price_date")
    ORDER_ID_FIELD_NUMBER: _ClassVar[int]
    USER_EMAIL_FIELD_NUMBER: _ClassVar[int]
    SYMBOL_FIELD_NUMBER: _ClassVar[int]
    SIDE_FIELD_NUMBER: _ClassVar[int]
    QUANTITY_FIELD_NUMBER: _ClassVar[int]
    PRICE_CENTS_FIELD_NUMBER: _ClassVar[int]
    PRICE_DATE_FIELD_NUMBER: _ClassVar[int]
    order_id: str
    user_email: str
    symbol: str
    side: Side
    quantity: int
    price_cents: int
    price_date: str
    def __init__(self, order_id: _Optional[str] = ..., user_email: _Optional[str] = ..., symbol: _Optional[str] = ..., side: _Optional[_Union[Side, str]] = ..., quantity: _Optional[int] = ..., price_cents: _Optional[int] = ..., price_date: _Optional[str] = ...) -> None: ...

class ApplyOrderResponse(_message.Message):
    __slots__ = ("outcome", "cash_cents", "position", "duplicate")
    OUTCOME_FIELD_NUMBER: _ClassVar[int]
    CASH_CENTS_FIELD_NUMBER: _ClassVar[int]
    POSITION_FIELD_NUMBER: _ClassVar[int]
    DUPLICATE_FIELD_NUMBER: _ClassVar[int]
    outcome: Outcome
    cash_cents: int
    position: int
    duplicate: bool
    def __init__(self, outcome: _Optional[_Union[Outcome, str]] = ..., cash_cents: _Optional[int] = ..., position: _Optional[int] = ..., duplicate: _Optional[bool] = ...) -> None: ...
