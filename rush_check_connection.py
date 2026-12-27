import os
import re
import sys
from urllib.parse import urlsplit
from importlib.metadata import version
import keyring
from openai import OpenAI, APIError

from rush_config import CONFIG

MODEL = CONFIG["model"]

def report_error(exc, key):
    response = getattr(exc, "response", None)
    print("  Ошибка:", type(exc).__name__, "HTTP", getattr(exc, "status_code", None))
    if response is None:
        return
    print("  Тип ответа:", response.headers.get("content-type", "не указан"),
          "| Размер ответа:", len(response.content), "байт")
    print("  Request ID:", response.headers.get("x-request-id") or "не передан")
    try:
        data = response.json()
    except ValueError:
        data = None
    if isinstance(data, dict):
        data = data.get("error", data)
        if isinstance(data, dict):
            for field in ("message", "code", "param", "type"):
                value = data.get(field)
                if isinstance(value, str):
                    value = value.replace(key, "[скрыто]")
                    print(" ", field, re.sub(r"sk-[A-Za-z0-9_-]+", "[скрыто]", " ".join(value.split()))[:500])

def main():
    key = keyring.get_password("RushAI", "OPENAI_API_KEY") or os.getenv("OPENAI_API_KEY", "").strip()
    if not key:
        print("В Windows не найден ключ Rush AI. Нажмите кнопку «Ключи и пароль» в Rush AI.cmd.")
        return
    print("Python", sys.version.split()[0], "| openai", version("openai"))
    proxies = [name for name in ("HTTPS_PROXY","HTTP_PROXY","ALL_PROXY") if os.environ.get(name)]
    print("Переменные прокси:", ", ".join(proxies) or "не заданы")
    with OpenAI(api_key=key, max_retries=0, timeout=25) as client:
        endpoint = urlsplit(str(client.base_url))
        print("Сервер API:", endpoint.hostname, "| стандартный путь /v1:", endpoint.path.rstrip("/") == "/v1")
        for label, check in [
            ("Доступ к модели", lambda: client.models.retrieve(MODEL)),
            ("Короткий запрос Responses", lambda: client.responses.create(model=MODEL, input="Reply OK.", max_output_tokens=128, store=False)),
        ]:
            print(label)
            try:
                result = check()
                print("  OK" if label == "Доступ к модели" or (result.output_text or "").strip() else "  Ответ получен, текст пуст")
            except APIError as exc:
                report_error(exc, key)

if __name__ == "__main__":
    main()
