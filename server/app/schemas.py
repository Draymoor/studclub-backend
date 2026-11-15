# Pydantic-схемы запросов и ответов. Валидация формы тела — здесь;
# бизнес-правила (пересечения, staleness, роли) остаются в сервисах.
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_serializer, model_validator
from pydantic_core import PydanticUndefined, PydanticOmit

# Поля тела приходят из request.state.json_body (миддварь читает поток один раз);
# типы намеренно мягкие: нестрогие значения даёт 400 с русским сообщением сервиса.
loose = ConfigDict(extra='allow', arbitrary_types_allowed=True)


class Out(BaseModel):
    # Ответы: верхний уровень сериализуется без null-ключей; вложенные объекты
    # (в т.ч. user в /api/session) сохраняют null-поля.
    model_config = ConfigDict()

    def model_dump(self, *, exclude_none=True, **kwargs):
        if exclude_none:
            data = super().model_dump(exclude_none=False, **kwargs)
            return {key: value for key, value in data.items() if value is not None}
        return super().model_dump(exclude_none=False, **kwargs)


class Slot(BaseModel):
    model_config = loose
    title: str | None = None
    roomId: str | None = None
    date: str | None = None
    startTime: str | None = None
    endTime: str | None = None


class LoginIn(BaseModel):
    model_config = loose
    login: str | None = None
    password: str | None = None


class RoomIn(BaseModel):
    model_config = loose
    name: str | None = None


class UserIn(BaseModel):
    model_config = loose
    login: str | None = None
    name: str | None = None
    role: str | None = None
    password: str | None = None


class UserPatchIn(BaseModel):
    model_config = loose
    name: str | None = None
    role: str | None = None
    password: str | None = None
    blocked: bool | None = None


class BookingSubmitIn(BaseModel):
    model_config = loose
    requestId: str | None = None
    title: str | None = None
    slots: list[Slot] | None = None
    replacesEventId: str | None = None


class BookingEditIn(BaseModel):
    model_config = loose
    original: Slot | None = None
    changes: Slot | None = None


class WithdrawIn(BaseModel):
    model_config = loose
    original: Slot | None = None


class PlacementIn(BaseModel):
    model_config = loose
    original: Slot | None = None
    placement: Slot | None = None


class RejectIn(BaseModel):
    model_config = loose
    original: Slot | None = None


class EventCreateIn(BaseModel):
    model_config = loose
    requestId: str | None = None
    title: str | None = None
    roomId: str | None = None
    date: str | None = None
    startTime: str | None = None
    endTime: str | None = None
    responsibleId: str | None = None


class BatchItem(BaseModel):
    model_config = loose
    id: str | None = None
    original: Slot | None = None
    placement: Slot | None = None


class EventMoveIn(BaseModel):
    model_config = loose
    requestId: str | None = None
    original: Slot | None = None
    changes: Slot | None = None


class BatchIn(BaseModel):
    model_config = loose
    requestId: str | None = None
    items: list[BatchItem] | None = None


# Ответы.

class UserOut(Out):
    id: str
    login: str
    name: str
    role: str
    blocked: bool


class SessionUserOut(Out):
    id: str
    login: str
    name: str
    role: str


class SessionOut(Out):
    user: SessionUserOut | None

    def model_dump(self, *, exclude_none=True, **kwargs):
        # user присутствует всегда (в т.ч. None -> гость): контракт /api/session.
        # Прямой вызов Out.model_dump в обход фильтрации None.
        return Out.model_dump(self, exclude_none=False, **kwargs)


class RoomOut(Out):
    id: str
    name: str


class EventOut(Out):
    id: str
    date: str
    roomId: str
    title: str
    startTime: str
    endTime: str
    ownerId: str | None
    responsible: str

    def model_dump(self, *, exclude_none=True, **kwargs):
        # ownerId присутствует всегда (None -> событие без владельца): контракт событий.
        return Out.model_dump(self, exclude_none=False, **kwargs)


class BookingOut(Out):
    # Контракт: eventId/replacesEventId присутствуют только при непустом значении.
    # Pydantic сериализует вложенные модели через Rust, минуя Python model_dump,
    # поэтому сериализуем через JSON с exclude_none=True и парсим обратно.
    id: str
    date: str
    roomId: str
    title: str
    startTime: str
    endTime: str
    status: str
    eventId: str | None = None
    replacesEventId: str | None = None

    def model_dump(self, **kwargs):
        import json
        kwargs['exclude_none'] = True
        json_str = self.model_dump_json(**kwargs)
        return json.loads(json_str)


class IncomingOut(BookingOut):
    applicantName: str | None = None


class ScheduleOut(Out):
    rooms: list[RoomOut]
    events: list[EventOut]


class ConflictEventOut(Out):
    id: str
    date: str
    roomId: str
    title: str
    startTime: str
    endTime: str


class ConflictOut(Out):
    bookingId: str
    events: list[ConflictEventOut]


class BookingSubmitOut(Out):
    bookings: list[BookingOut]
    conflicts: list[ConflictOut]


class BookingDetailOut(Out):
    # Контракт: eventId/replacesEventId присутствуют только при непустом значении.
    # Pydantic сериализует вложенные модели через Rust, минуя Python model_dump,
    # поэтому сериализуем через JSON с exclude_none=True и парсим обратно.
    booking: BookingOut
    rooms: list[RoomOut]

    def model_dump(self, **kwargs):
        import json
        kwargs['exclude_none'] = True
        json_str = self.model_dump_json(**kwargs)
        return json.loads(json_str)


class UserBookingsOut(Out):
    # Список заявок без weekStart: /api/me/bookings -> {bookings, rooms}.
    # Контракт: eventId/replacesEventId присутствуют только при непустом значении.
    # Pydantic сериализует вложенные модели через Rust, минуя Python model_dump,
    # поэтому сериализуем через JSON с exclude_none=True и парсим обратно.
    bookings: list[BookingOut]
    rooms: list[RoomOut]

    def model_dump(self, **kwargs):
        import json
        kwargs['exclude_none'] = True
        json_str = self.model_dump_json(**kwargs)
        return json.loads(json_str)


class CountOut(Out):
    count: int


class PublishOut(Out):
    publishedCount: int
    affectedWeeks: list[str]


class IdOut(Out):
    id: str


class BatchOut(Out):
    movedCount: int


class ErrorOut(BaseModel):
    message: str


class HealthOut(Out):
    status: str
    database: str