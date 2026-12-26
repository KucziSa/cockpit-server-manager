# Stan projektu 26 grudnia 2026

## v0.4.4 — Machine Learning w Immich

Rozdzielono port hosta, port serwera i port ML w szablonie Compose. Istniejące instalacje mają w widoku Immich przycisk „Sprawdź Machine Learning”.

## v0.4.3 — Otwieranie i zapis dokumentów OnlyOffice

Proxy przekazuje prefiks edytora tylko w X-Forwarded-Host i kieruje powiadomienia o zapisie do Seahub. Diagnostyka sprawdza obie trasy.

## v0.4.2 — Odzyskiwanie Seafile i OnlyOffice

Odzyskiwanie Seafile obsługuje również dotychczasowe dane bez wersji w manifeście. Formularz pokazuje wykryte wydania i przyjmuje brakujące numery.

## v0.4.1 — Automatyczne rozpoznanie wersji Immich przy odzyskiwaniu

W formularzu odzyskiwania pole wersji jest opcjonalne. Panel pobiera obrazy aplikacji po sprawdzeniu historii zachowanej bazy.

## v0.4.0 — Dysk systemowy i usuwanie aplikacji

Jedna wtyczka obsługuje dane na partycji Debiana lub osobnym dysku. Wybór jest wspólny dla obu aplikacji. Usunięcie plików projektu pozostawia biblioteki i bazy. Przejście z v3 na v4 pozostaje odrębnym krokiem po odzyskaniu Immich.

## v0.3.0 — Konfigurator i migracja Immich

Konfigurator Immich działa w jednej wtyczce Procesy. Nowa instalacja i odzyskiwanie tworzą pliki. Osobne operacje obejmują zmianę v3 na v4.0.1 z zachowaniem PostgreSQL 14 i opcjonalną późniejszą migrację do 19. Sprawdzono lokalnie. Zakres wydania obejmuje paczkę na Macu i GitHub, bez wdrażania na serwerze.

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
