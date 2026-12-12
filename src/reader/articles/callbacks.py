from aiogram.filters.callback_data import CallbackData


class RetrySave(CallbackData, prefix="s"):
    id: int
