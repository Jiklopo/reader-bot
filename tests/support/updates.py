from itertools import count

from aiogram.types import (
    CallbackQuery,
    Chat,
    Message,
    MessageEntity,
    MessageOriginChannel,
    MessageOriginChat,
    MessageOriginHiddenUser,
    MessageOriginUnion,
    MessageOriginUser,
    PhotoSize,
    Update,
    User,
    Video,
)

from tests.support.fake_session import FIXED_DT

_ids = count(1)


def user(telegram_id: int) -> User:
    return User(id=telegram_id, is_bot=False, first_name=f"user{telegram_id}")


def message(
    telegram_id: int,
    text: str | None,
    entities: list[MessageEntity] | None = None,
    **fields: object,
) -> Update:
    return Update(
        update_id=next(_ids),
        message=Message(
            message_id=next(_ids),
            date=FIXED_DT,
            chat=Chat(id=telegram_id, type="private"),
            from_user=user(telegram_id),
            text=text,
            entities=entities,
            **fields,  # pyright: ignore[reportArgumentType]
        ),
    )


def url_entities(text: str) -> list[MessageEntity]:
    entities: list[MessageEntity] = []
    offset = 0
    for word in text.split(" "):
        if word.startswith(("http://", "https://")):
            entities.append(
                MessageEntity(
                    type="url",
                    offset=len(text[:offset].encode("utf-16-le")) // 2,
                    length=len(word.encode("utf-16-le")) // 2,
                )
            )
        offset += len(word) + 1
    return entities


def link(telegram_id: int, text: str) -> Update:
    return message(telegram_id, text, url_entities(text) or None)


def channel(message_id: int, chat_id: int = -1001234567890, username: str | None = None) -> MessageOriginChannel:
    chat = Chat(id=chat_id, type="channel", title="Channel", username=username)
    return MessageOriginChannel(date=FIXED_DT, chat=chat, message_id=message_id)


def from_user(telegram_id: int = 777) -> MessageOriginUser:
    return MessageOriginUser(date=FIXED_DT, sender_user=user(telegram_id))


def from_hidden_user() -> MessageOriginHiddenUser:
    return MessageOriginHiddenUser(date=FIXED_DT, sender_user_name="Hidden")


def from_group() -> MessageOriginChat:
    return MessageOriginChat(date=FIXED_DT, sender_chat=Chat(id=-1009876, type="supergroup", title="Group"))


def forward(telegram_id: int, text: str | None, origin: MessageOriginUnion) -> Update:
    return message(telegram_id, text, url_entities(text or "") or None, forward_origin=origin)


def photo(telegram_id: int, caption: str | None, origin: MessageOriginUnion | None = None) -> Update:
    size = PhotoSize(file_id="photo", file_unique_id="photo", width=10, height=10)
    entities = url_entities(caption or "") or None
    return message(telegram_id, None, photo=[size], caption=caption, caption_entities=entities, forward_origin=origin)


def video(telegram_id: int, caption: str | None, origin: MessageOriginUnion | None = None) -> Update:
    clip = Video(file_id="video", file_unique_id="video", width=10, height=10, duration=1)
    entities = url_entities(caption or "") or None
    return message(telegram_id, None, video=clip, caption=caption, caption_entities=entities, forward_origin=origin)


def command(telegram_id: int, name: str) -> Update:
    text = f"/{name}"
    return message(telegram_id, text, [MessageEntity(type="bot_command", offset=0, length=len(text))])


def callback(telegram_id: int, data: str, message_id: int = 1) -> Update:
    return Update(
        update_id=next(_ids),
        callback_query=CallbackQuery(
            id=str(next(_ids)),
            from_user=user(telegram_id),
            chat_instance="test",
            data=data,
            message=Message(
                message_id=message_id,
                date=FIXED_DT,
                chat=Chat(id=telegram_id, type="private"),
                text="card",
            ),
        ),
    )
