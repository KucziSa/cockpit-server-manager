# Stan projektu 24 grudnia 2026

## v0.2.0 — Zasilanie i czas

Panel zawiera 16 widoków. Harmonogram i ustawienia kart zaczynają działać po potwierdzeniu w Zasilanie i czas. Nowe instalacje pobierają ethtool.

Wersja do prób na Debianie 13. Zmiany dotyczą nowego pakietu Cockpita `server-manager` w katalogu `plugin/`. Pakiet działa samodzielnie, włącznie z aktualizacją rozpoznanych projektów Compose. Zachowano pliki poprzedniej strony po przełączeniu nginx. Wdrożono panel i portal na Debianie 13.7. Sprawdzono dotychczasowe witryny nginx, kontenery, SMART i identyfikator dysku danych. Obie dotychczasowe instalacje przeszły kontrolę verify-update bez zmiany obrazów.

| Obszar | Działa w testach lokalnych | Wymaga próby na Debianie |
| --- | --- | --- |
| Cockpit | 15 widoków, motywy, formularze i zadania z symulowanym mostem Cockpita | logowanie, uprawnienia, systemd i ponowne połączenie |
| Instalacja | eksport ZIP, Compose, pliki prywatne, wykrycie konfliktu na pulpicie | pakiety APT, uprawnienia kont na docelowym pulpicie |
| Dyski | kontrola UUID, brak zapisu przy błędzie, tworzenie katalogów, progi 80/90/95%, testy wycofania fstab | odzyskanie kopii, rozbudowa migracji |
| Immich | Compose 4 usług, świeża konfiguracja v4.0.1, blokada zmiany głównej wersji | pobranie obrazów, konto, przesłanie zdjęcia i restart |
| Seafile i OnlyOffice | Compose 6 usług, wspólny JWT, plik proxy, zachowanie ustawień | logowanie, otwarcie i zapis DOCX w LAN i Tailscale |
| Portal | test nginx, HTTP na lokalnym porcie testowym, linki LAN i Serve, Chrome na 4 szerokościach | test spoza LAN przez Serve |
| SSH i sieć | odczyt stanu, próba dodatkowego portu i wycofanie w symulacji, adres Tailscale | OpenSSH, sesja z drugiego urządzenia, trasy i SMB |
| Aktualizacje i kopie | blokady, symulowane pobieranie, wykrycie błędów, zapis strumieniowy | działające kontenery, SQL, duży zbiór, test odtworzenia |

Lista ograniczeń jest w [KNOWN_ISSUES.md](KNOWN_ISSUES.md). Polecenia testowe i scenariusze wdrożeniowe zawiera [TESTING.md](TESTING.md).
