"""Klient kanału poleceń i podsumowań przez Supabase PostgREST.

Kontrakt bazy dla tej wersji klienta:

* ``commands`` ma kolumny ``id`` (UUID), ``installation_id`` (tekst),
  ``status`` (tekst), ``created_at`` oraz ``expires_at`` (timestamptz),
  ``event_id`` (UUID), ``type`` (START albo STOP) i opcjonalne ``payload``
  (jsonb). Dostępne są tylko polecenia danej instalacji. Czytane są polecenia
  ze statusem ``pending``. Czas wygaśnięcia sprawdza lokalny konsument.
* ``rpc/collector_acknowledge(p_installation_id text, p_command_id uuid,
  p_status text, p_details jsonb)`` atomowo zmienia status polecenia danej
  instalacji. Musi być idempotentne, odrzucać nieprawidłowe przejścia i nie
  pozwalać na cofnięcie statusu. Powinno zwracać JSON opisujący wynik.
* ``rpc/collector_publish_status(p_installation_id text, p_payload jsonb)``
  aktualizuje status danej instalacji. ``p_payload.revision`` to dodatni,
  trwale rosnący numer wersji, zapisywany lokalnie. Baza odrzuca starsze wersje
  zdarzeń i akceptować powtórzenia tej samej wersji bez zmiany wyniku.
* ``rpc/collector_post_summary(p_installation_id text, p_kind text,
  p_payload jsonb)`` utrwala podsumowanie. ``p_payload.message_id`` jest
  stabilnym identyfikatorem publikacji z lokalnej kolejki. ``object_id``
  identyfikuje obiekt, a ``revision`` to jego dodatnia wersja. Baza wymaga
  unikalności dla (installation_id, message_id), akceptuje powtórzenia i
  nie pozwala starszej wersji zastąpić nowszej wersji tego samego rekordu.

Funkcje i tabele należy utworzyć osobnymi migracjami. RLS i uprawnienia RPC
muszą na podstawie zweryfikowanej tożsamości tokenu ograniczać dostęp do
przypisanej instalacji. Sam parametr installation_id nie jest dowodem
uprawnień. Token kolektora nie może nadawać dostępu administratora ani
umożliwiać publikacji do innych instalacji. Nagłówki uwierzytelnienia nigdy
nie są logowane przez ten moduł.

Operacje sieciowe zgłaszają RemoteError, jeśli wynik jest nieznany lub błąd
jest trwały. Wywołujący odpowiada za zapis zmian do trwałej lokalnej kolejki,
ponowienia z opóźnieniem i uzgadnianie stanu po wznowieniu. Timeout po
wysłaniu żądania nie dowodzi, że serwer go nie wykonał.
"""

from __future__ import annotations

import json
from .auth import AuthenticationError
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen


class RemoteError(Exception):
    """Błąd komunikacji bez danych uwierzytelniających w treści wyjątku."""

    def __init__(self, message: str, *, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


class RemoteClient:
    """Klient dla jednej instalacji kolektora.

    ``token`` jest tokenem użytkownika lub usługi ograniczonym do instalacji.
    Jeżeli klucz projektu Supabase różni się od tokenu JWT, należy przekazać
    go jako ``api_key``. Bez niego klient używa wartości ``token`` również
    jako nagłówka apikey. Nie należy używać klucza service_role w kliencie.
    """

    def __init__(
        self,
        url: str,
        token: str,
        installation_id: str,
        *,
        api_key: str | None = None,
        timeout: float = 10.0,
    ) -> None:
        parsed = urlsplit(url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("url musi być adresem HTTP(S) projektu Supabase")
        if parsed.scheme == "http" and parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError("Połączenie Supabase wymaga HTTPS poza lokalnym serwerem testowym")
        if parsed.query or parsed.fragment or parsed.username or parsed.password:
            raise ValueError("url nie może zawierać danych logowania ani parametrów")
        if not token or not installation_id or timeout <= 0:
            raise ValueError("token, installation_id i dodatni timeout są wymagane")
        if api_key is not None and not api_key:
            raise ValueError("api_key nie może być pusty")
        self._base_url = url.rstrip("/") + "/rest/v1"
        self._token = token
        if callable(token) and api_key is None:
            raise ValueError("api_key jest wymagany dla dostawcy tokenu")
        self._api_key = api_key if api_key is not None else token
        self._installation_id = installation_id
        self._timeout = timeout

    def _request(
        self,
        method: str,
        path: str,
        *,
        query: dict[str, str] | None = None,
        body: dict[str, Any] | None = None,
    ) -> Any:
        target = self._base_url + path
        if query:
            target += "?" + urlencode(query)
        data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
        try:
            token = self._token() if callable(self._token) else self._token
        except AuthenticationError as error:
            raise RemoteError(str(error)) from None
        request = Request(target, data=data, method=method, headers={
            "apikey": self._api_key, "Authorization": "Bearer " + token,
            "Accept": "application/json", "Content-Type": "application/json"})
        try:
            with urlopen(request, timeout=self._timeout) as response:
                response_data = response.read()
        except HTTPError as error:
            if error.code == 401 and callable(self._token) and hasattr(self._token, 'invalidate'):
                self._token.invalidate()
            # Odpowiedź może zawierać dane użytkowników lub informacje o bazie.
            raise RemoteError("Błąd HTTP podczas komunikacji z Supabase", status_code=error.code) from None
        except (URLError, TimeoutError, OSError) as error:
            raise RemoteError("Nie udało się połączyć z Supabase") from None

        if not response_data:
            return None
        try:
            return json.loads(response_data)
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise RemoteError("Supabase zwrócił niepoprawną odpowiedź JSON") from None

    def fetch_pending_commands(self) -> list[dict[str, Any]]:
        """Pobierz niepotwierdzone polecenia. Wygaśnięcie sprawdza konsument."""
        response = self._request(
            "GET",
            "/commands",
            query={
                "installation_id": "eq." + self._installation_id,
                "status": "eq.pending",
                "order": "created_at.asc,id.asc",
                "limit": "100",
            },
        )
        if not isinstance(response, list) or any(not isinstance(item, dict) for item in response):
            raise RemoteError("Supabase zwrócił niepoprawną listę poleceń")
        return response

    def acknowledge(
        self, command_id: str, status: str, details: dict[str, Any] | None = None
    ) -> Any:
        """Potwierdź polecenie po utrwaleniu jego skutku w lokalnej bazie."""
        if not command_id or not status:
            raise ValueError("command_id i status są wymagane")
        return self._request(
            "POST",
            "/rpc/collector_acknowledge",
            body={
                "p_installation_id": self._installation_id,
                "p_command_id": command_id,
                "p_status": status,
                "p_details": details,
            },
        )

    def publish_status(self, payload: dict[str, Any]) -> Any:
        """Opublikuj status kolektora z monotoniczną wersją ustaloną lokalnie."""
        if not isinstance(payload, dict):
            raise ValueError("payload musi być słownikiem")
        return self._request(
            "POST",
            "/rpc/collector_publish_status",
            body={"p_installation_id": self._installation_id, "p_payload": payload},
        )

    def post_summary(self, kind: str, payload: dict[str, Any]) -> Any:
        """Opublikuj podsumowanie z trwałym identyfikatorem wiadomości."""
        if not kind or not isinstance(payload, dict) or not payload.get("message_id"):
            raise ValueError("kind oraz payload.message_id są wymagane")
        return self._request(
            "POST",
            "/rpc/collector_post_summary",
            body={
                "p_installation_id": self._installation_id,
                "p_kind": kind,
                "p_payload": payload,
            },
        )
