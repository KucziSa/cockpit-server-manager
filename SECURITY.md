# SECURITY.md — Zasady bezpieczeństwa

## 1. Model uprawnień

- Brak dodatkowego serwera HTTP ani demona REST działającego z uprawnieniami `root`.
- Cała komunikacja między przeglądarką a hostem odbywa się wyłącznie przez wbudowany mechanizm **Cockpit** (`cockpit.spawn` z `superuser: 'require'`), który korzysta z autoryzacji PAM/Polkit/sudo systemu Debian.
- Zwykli użytkownicy systemu nie są dodawani do grupy `docker` (grupa `docker` jest równoważna uprawnieniom `root`).

## 2. Ochrona przed wstrzykiwaniem poleceń (Command Injection)

- Zakaz używania `shell=True`, `os.system`, `eval`, `exec`, `cockpit.script` z interpolacją danych użytkownika.
- Wszystkie komendy systemowe są wywoływane wyłącznie jako tablice argumentów (`subprocess.run([...])`) z jawnym timeoutem i czystym środowiskiem (`LC_ALL=C.UTF-8`).
- Wszystkie dane wejściowe przechodzą rygorystyczną walidację w `backend/core/validation.py`:
  - Nazwy użytkowników Linux/Samba: `^[a-z_][a-z0-9_-]{0,31}$` (z blokadą `root` i kont o UID < 1000).
  - Nazwy udziałów Samba: `^[A-Za-z0-9._-]{1,64}$` (blokada sekcji specjalnych `global`, `homes`, `printers`, `print$`).
  - Porty: liczby całkowite `1..65535`.
  - Ścieżki plików: bezwzględne, kanonizowane (`Path.resolve()`), zakaz `..`, znaków kontrolnych, bajtów NUL i zapisu przez nieoczekiwane dowiązania symboliczne (`O_NOFOLLOW`).
  - UUID dysków: walidacja formatu UUID/FAT-ID/PARTUUID bez znaków specjalnych powłoki.
  - Nazwy jednostek systemd, kontenerów Docker i hostów: białe listy znaków.

## 3. Zarządzanie sekretami i hasłami

- Sekrety (hasła baz danych, klucze JWT, hasła Samba, hasła administratora Seafile) **nigdy** nie trafiają do:
  - argumentów wiersza poleceń (`argv` — widocznych w `ps`),
  - kodu źródłowego ani repozytorium Git,
  - `localStorage` ani `sessionStorage` przeglądarki,
  - plików logów zadań (`/var/lib/server-manager/jobs/*.log` przechodzą przez filtr redakcji sekretów).
- Hasła przekazywane z UI lecą wyłącznie przez `stdin` procesu backendowego.
- Pliki z sekretami (`.env`, `/etc/server-manager/`, `/srv/archive/.server-manager/secrets/`) tworzone są atomowo z `umask 077` i uprawnieniami `0600` / katalogi `0700`.
- Katalog `/srv/archive/.server-manager/` jest jawnie blokowany przed udostępnieniem przez Sambę i nginx.

## 4. Ochrona danych dyskowych (Anti-Data-Loss)

- Domyślne operacje montowania i konfiguratora są w 100% niedestrukcyjne.
- Formatowanie (`mkfs`) i partycjonowanie są wyizolowane do dedykowanego trybu przygotowania dysku, który:
  - odmawia wykonania na dysku systemowym (wykrywanym przez `findmnt /`, `/boot`, `/boot/efi`, swap oraz drzewo urządzeń nadrzędnych `lsblk -s`),
  - odmawia wykonania na zamontowanym urządzeniu lub urządzeniu z aktywnymi kontenerami,
  - wymaga jawnego tokenu potwierdzenia (powtórzenie modelu/ścieżki urządzenia).
- Przed każdą modyfikacją `/etc/fstab` tworzona jest kopia zapasowa w `/var/backups/server-manager/fstab/`.
- Przed uruchomieniem Immich i Seafile działa **Mount Guard** weryfikujący rzeczywisty punkt montowania (`findmnt`), zgodność UUID z oczekiwanym dyskiem oraz obecność katalogów. Tryb zewnętrzny wymaga odrębnego montowania. Tryb systemowy wymaga potwierdzenia UUID partycji / i dopuszcza wyłącznie /srv/server-manager-data. Dostęp do plików odzyskiwania w ukrytym katalogu .server-manager ograniczono do administratora.

## 5. Content Security Policy (CSP) Cockpita

Manifest wtyczki wymusza:
```text
default-src 'self'; connect-src 'self' ws: wss:; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'
```
- Brak zdarzeń inline (`onclick`, `onchange`, itp.) w HTML.
- Brak zewnętrznych skryptów, stylów i fontów (zero CDN).
- Brak `innerHTML` z niezaufanymi danymi (używane są bezpieczne helpery `textContent` i `createElement`).

## 6. Bezpieczeństwo usług sieciowych

- **Samba**: rola administratora udziałów nie nadaje `sudo`; usuwanie konta Samba nie usuwa konta Linux ani katalogu domowego; zakaz `chmod 777`; przed reloadem zawsze `testparm -s`; niezarządzane sekcje `smb.conf` są zachowywane.
- **Tailscale**: prywatny dostęp w tailnecie domyślnie; `Tailscale Funnel` (publiczny internet) wyłączony domyślnie i oznaczony wyraźnym ostrzeżeniem; zachowywane są obce reguły Serve.
- **nginx**: przed każdym przeładowaniem `nginx -t`; automatyczny rollback pliku witryny przy błędzie testu; zachowywanie istniejących witryn innych aplikacji.
- **Docker**: zakaz automatycznego `docker system prune`; ochrona zewnętrznych kontenerów, obrazów i wolumenów.

## SSH, eksport i publikacja

W czasie próby SSH zachowaj drugą sesję oraz dostęp przez Cockpit lub konsolę fizyczną. Nie restartuj maszyny. Zatwierdź dopiero po udanym nowym logowaniu. Timer wycofania jest tymczasowy.

ZIP z konfiguracją nowej maszyny zawiera hasła i klucze w postaci jawnej. Przechowuj go jak prywatną kopię zapasową. Serwer zapisuje zestaw po obniżeniu uprawnień do wybranego użytkownika. Przy konflikcie katalogów przerywa operację. Nie publikuj prywatnego zestawu w nginx ani Sambie.

W katalogu portalu znajdują się statyczne zasoby i publiczne adresy usług. Nazwy i opisy są widoczne dla wszystkich odwiedzających. Nie umieszczaj w nich sekretów. Pliki konfiguracyjne usług, logi i SQL mogą zawierać dane poufne nawet przy włączonym maskowaniu.
