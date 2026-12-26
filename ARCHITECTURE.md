# ARCHITECTURE.md — Architektura systemu

## v0.4.4 — Machine Learning w Immich

Port z formularza steruje publikacją portu HTTP hosta. Jawne wartości IMMICH_PORT w usługach Compose mają pierwszeństwo przed wspólnym .env. W sieci projektu serwer używa 2283, a immich-machine-learning używa 3003. Test połączenia wykonuje żądanie GET /ping z immich_server.

## v0.4.0 — Dysk systemowy i usuwanie aplikacji

Przykłady z /srv/archive dotyczą trybu external. Po jawnym wyborze trybu system wspólnym katalogiem danych i metadanych jest /srv/server-manager-data na partycji /. Jednostki systemd korzystają z RequiresMountsFor dla wybranego katalogu i sprawdzają UUID przez ExecStartPre. Operacja remove_app zachowuje katalogi danych i metadane odtwarzania.

## 1. Przegląd warstw

System składa się z czterech wyraźnie rozdzielonych warstw:

1. **Warstwa prezentacji (`plugin/cockpit/`)** — instalowana w `/usr/share/cockpit/server-manager/`:
   - Jednostronicowa, modularna aplikacja Cockpit (Vanilla ES Modules, brak frameworków i CDN).
   - `manifest.json` rejestruje wtyczkę pod etykietą **„Procesy”** z rygorystyczną polityką CSP.
   - `components/` dostarcza wspólne prymitywy: komunikację z backendem (`api.js`), i18n (`i18n.js`), zarządzanie stanem i pollingiem zadań (`store.js`), natywne `<dialog>` potwierdzeń (`modal.js`), toasty (`toast.js`), formatowanie/bezpieczne budowanie DOM (`dom.js`), wykresy/paski zużycia (`ui.js`).
   - `modules/` zawiera 13 niezależnych widoków odpowiadających sekcjom specyfikacji.

2. **Warstwa backendu (`plugin/backend/`)** — instalowana w `/usr/local/lib/server-manager/backend/`:
   - Punkt wejścia `cli.py` wywoływany przez Cockpit:
     `cockpit.spawn(['/usr/bin/python3', '/usr/local/lib/server-manager/backend/cli.py', <module>, <action>, ...], { superuser: 'require', err: 'message' })`
   - Brak dodatkowego serwera HTTP ani demona API działającego jako `root`. Uprawnienia deleguje wyłącznie Cockpit (Polkit / sudo).
   - Dane wrażliwe (hasła, sekrety, formularze) przekazywane są jako JSON na `stdin`, nigdy w argumentach CLI.
   - Każdy moduł domenowy (`storage/`, `docker/`, `apps/`, `immich/`, `seafile/`, `samba/`, `tailscale/`, `nginx/`, `ssh/`, `system/`, `backup/`) korzysta ze wspólnego rdzenia `core/`.

3. **Warstwa długotrwałych zadań i ochrony dysku (`systemd` + `/var/lib/server-manager/`)**:
   - Długie operacje (instalacja pakietów, `docker compose pull/up`, aktualizacje, backupy, formatowanie) są uruchamiane asynchronicznie przez `systemd-run --collect --unit=server-manager-job-<id>` i synchronizowane blokadami `flock` w `/var/lib/server-manager/locks/`.
   - Stan zadania (`<id>.json`) oraz strumieniowany dziennik (`<id>.log`) przetrwają zamknięcie lub odświeżenie karty przeglądarki.
   - Katalog `/var/lib/server-manager/` ma uprawnienia `0700` (właściciel `root`).
   - Dedykowane jednostki systemd zarządzają stosami Docker:
     - `server-manager-immich.service`
     - `server-manager-seafile.service`
   - Każda jednostka zawiera:
     - `Requires=docker.service`
     - `After=docker.service network-online.target`
     - `RequiresMountsFor=/srv/archive`
     - `ExecStartPre=/usr/bin/python3 /usr/local/lib/server-manager/backend/cli.py storage verify-guard --app <app>`
   - Kontenery Compose mają `restart: "no"` — dzięki temu autostart zależy wyłącznie od `systemctl enable/disable` jednostki systemd, a zatrzymanie/uruchomienie aplikacji jest w 100% niezależne od autostartu.

4. **Warstwa danych, konfiguracji i konfiguracji przenośnej**:
   - **Kod wtyczki (tylko odczyt)**: `/usr/share/cockpit/server-manager/` i `/usr/local/lib/server-manager/`
   - **Konfiguracja systemowa hosta**: `/etc/server-manager/` (`0700`):
     - `config.json` — konfiguracja lokalna wtyczki (oczekiwany UUID dysku danych, punkt montowania, konfiguracja dashboardu, tryb dostępu, porty)
     - `stacks/immich/{compose.yaml,.env}` (`0600`)
     - `stacks/seafile/{compose.yaml,.env}` (`0600`)
   - **Dane użytkownika na osobnym dysku**: `/srv/archive/`:
     - `/srv/archive/immich/{library,cache,postgres}`
     - `/srv/archive/seafile/{data,mysql,onlyoffice}`
   - **Przenośna konfiguracja odzyskiwania**: `/srv/archive/.server-manager/` (`0700`, wykluczony z nginx i Samby):
     - `manifest.json` — metadane serwera, zainstalowane wersje aplikacji i baz danych, porty, autostart
     - `stacks/` — kopie konfiguracji Compose i metadanych środowiska
     - `secrets/` — zabezpieczone kopie sekretów (`0600`, opcjonalnie szyfrowane przy eksporcie za pomocą `openssl enc -aes-256-cbc -pbkdf2`)
     - `samba.json`, `dashboard.json`, `tailscale-serve.json` — przenośne konfiguracje modułów

---

## 2. Architektura sieciowa Seafile + OnlyOffice (LAN i Tailscale)

Najczęstszym źródłem błędów w integracji Seafile + OnlyOffice są:
- mieszanie adresów wewnętrznych kontenerów z adresami widocznymi z przeglądarki,
- `mixed content` (HTTPS dla Seafile i HTTP dla OnlyOffice),
- nieprawidłowy `FILE_SERVER_ROOT`, `CSRF_TRUSTED_ORIGINS` lub niezgodny sekret JWT.

### Rozwiązanie architektoniczne

1. **Wspólna sieć Docker**: `seafile-net` (bridge). Kontenery komunikują się po nazwach usług (`db`, `redis`, `seafile`, `onlyoffice-postgres`, `onlyoffice-rabbitmq`, `onlyoffice`).
2. **Bramka nginx na hoście (jeden spójny punkt wejścia)**:
   - Kontener `seafile` nasłuchuje wyłącznie na `127.0.0.1:18080`.
   - Kontener `onlyoffice` nasłuchuje wyłącznie na `127.0.0.1:16233`.
   - **nginx** na porcie `8080` obsługuje:
     - `/` → proxy do `http://127.0.0.1:18080` (Seafile + `/seafhttp` + WebSocket).
     - Dokładna ścieżka `/onlyoffice/editor-callback/` → Seahub na `http://127.0.0.1:18080`. Pełna ścieżka i podpis są przekazywane do Seafile.
     - `/onlyoffice/` → proxy do `http://127.0.0.1:16233/` z nagłówkami `X-Forwarded-Host: $http_host/onlyoffice`, `X-Forwarded-Proto` oraz `Upgrade` i `Connection` dla WebSocket. Nginx usuwa `X-Forwarded-Prefix`, aby OnlyOffice nie dodawał ścieżki drugi raz.
   - Zastane proxy na porcie 6233 wymaga porównania z nową konfiguracją.
3. **Dostęp lokalny (LAN) oraz zdalny przez Tailscale (HTTPS)**:
   - W trybie **Tailscale HTTPS (rekomendowany dla pracy zdalnej i lokalnej przez tailnet)**:
     - `tailscale serve --bg --https=8443 http://127.0.0.1:8080` (lub skonfigurowany port HTTPS).
     - Jeden kanoniczny adres HTTPS `https://<magicdns>:8443` udostępnia zarówno Seafile (`/`), jak i OnlyOffice (`/onlyoffice/`), eliminując całkowicie problem mixed-content i otwierania portów na routerze.
     - `ONLYOFFICE_APIJS_URL` używa ścieżki relatywnej `/onlyoffice/web-apps/apps/api/documents/api.js` (lub kanonicznego origin), a `seahub_settings.py` utrzymuje `CSRF_TRUSTED_ORIGINS` zsynchronizowany z adresem LAN oraz MagicDNS.
   - Diagnostyka sprawdza połączenie z `http://seafile`, ale faktyczny adres pobierania i zapisu zależy od konfiguracji Seafile. Wymaga sprawdzenia w przeglądarce oraz z kontenera.


---

## 3. Wzorzec ustandaryzowanej odpowiedzi backendu

Każde wywołanie `backend/cli.py` zwraca pojedynczy dokument JSON na `stdout`:

```json
{
  "ok": true,
  "module": "storage",
  "action": "list",
  "timestamp": "2026-12-23T22:00:00Z",
  "data": {}
}
```

W przypadku błędu (kod wyjścia `1`):

```json
{
  "ok": false,
  "error": {
    "code": "MOUNT_GUARD_FAILED",
    "message": "Dysk danych /srv/archive nie jest zamontowany lub ma niezgodny UUID.",
    "details": {},
    "remediation": "Zamontuj dysk danych w zakładce Dyski i pamięć masowa."
  }
}
```

---

## 4. Ścieżki instalacyjne i granice odpowiedzialności

| Element | Ścieżka w repozytorium (`plugin/`) | Ścieżka docelowa w Debianie |
| --- | --- | --- |
| Frontend Cockpit | `cockpit/` | `/usr/share/cockpit/server-manager/` |
| Backend Python | `backend/` | `/usr/local/lib/server-manager/backend/` |
| Szablony i stosy | `stacks/`, `templates/` | `/usr/local/lib/server-manager/{stacks,templates}/` |
| Konfiguracja lokalna | — (generowana) | `/etc/server-manager/` (`0700`) |
| Stan zadań i blokady | — (runtime) | `/var/lib/server-manager/` (`0700`) |
| Strona startowa nginx | `templates/dashboard/` | `/var/www/server-manager/` |
| Dane aplikacji | — (dysk danych) | `/srv/archive/{immich,seafile}/` |
| Konfiguracja przenośna | — (dysk danych) | `/srv/archive/.server-manager/` (`0700`) |

## Dodatkowe moduły

`backend/core/bundle.py` i `cockpit/modules/installation.js` generują osobne pliki środowiska do nowej instalacji. Współdzielą szablony Compose z instalatorem. `backend/ssh/manager.py` czyta stan OpenSSH, zarządza usługą i obsługuje czasową próbę portu.

Timer `server-manager-links.timer` odświeża publiczny plik `services.json` mniej więcej raz na minutę. Portal odczytuje adresy co 30 sekund i przy powrocie na kartę. W razie braku rejestru używa danych z HTML. Publikacja sprawdza odpowiedź HTTP i w razie błędu przywraca poprzednie pliki.
