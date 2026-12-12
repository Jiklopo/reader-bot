from itertools import count

from aiogram.types import CallbackQuery, Chat, Message, MessageEntity, Update, User

from tests.support.fake_session import FIXED_DT

_ids = count(1)


def user(telegram_id: int) -> User:
    return User(id=telegram_id, is_bot=False, first_name=f"user{telegram_id}")


def message(telegram_id: int, text: str, entities: list[MessageEntity] | None = None) -> Update:
    return Update(
        update_id=next(_ids),
        message=Message(
            message_id=next(_ids),
            date=FIXED_DT,
            chat=Chat(id=telegram_id, type="private"),
            from_user=user(telegram_id),
            text=text,
            entities=entities,
        ),
    )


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
