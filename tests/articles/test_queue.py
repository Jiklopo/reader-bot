from reader.app import App
from reader.articles.queue import QueueService, cursor_of
from reader.articles.repository import ArticleRepository
from tests.support.articles import make_user, seed


async def test_page_of_an_empty_queue_has_no_items_and_no_neighbours(app: App) -> None:
    user = await make_user(app)
    _ = await seed(app, user, "done", status="read")

    async with app.sessions.begin() as session:
        page = await QueueService(ArticleRepository(session)).page(user, None)

    assert (list(page.items), page.has_prev, page.has_next) == ([], False, False)


async def test_page_with_a_cursor_goes_forward_by_default(app: App) -> None:
    user = await make_user(app)
    items = [await seed(app, user, f"article {index:02d}", minute=index) for index in range(15)]

    async with app.sessions.begin() as session:
        page = await QueueService(ArticleRepository(session)).page(user, cursor_of(items[2]))

    assert ([item.id for item in page.items], page.has_prev, page.has_next) == (
        [item.id for item in items[3:13]],
        True,
        True,
    )
