import httpx
import httpx2


class Recorder:
    def __init__(self, *responses: httpx.Response | Exception) -> None:
        self.responses: list[httpx.Response | Exception] = list(responses)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        response = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        if isinstance(response, Exception):
            raise response
        return response


class Recorder2:
    def __init__(self, *responses: httpx2.Response | Exception) -> None:
        self.responses: list[httpx2.Response | Exception] = list(responses)
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        response = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        if isinstance(response, Exception):
            raise response
        return response
