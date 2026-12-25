# Odzyskiwanie po reinstalacji Debiana

**Dane na dysku systemowym** mogą zostać nadpisane podczas instalacji Debiana. Zanim zaczniesz, zabezpiecz cały katalog `/srv/server-manager-data` wraz z ukrytą konfiguracją, spójną kopią baz i prywatnym ZIP na innym urządzeniu. Przed kopiowaniem katalogów baz zatrzymaj usługi. Jeśli usunięto tylko aplikację, pozostaw wybraną lokalizację i od razu użyj odzyskiwania. [Instrukcja zmiany dysku](../README.md#jak-usunąć-aplikację-i-zmienić-dysk).

## Zachowany dysk zewnętrzny

1. Zachowaj oddzielną kopię bibliotek, zrzutów SQL, plików środowiska i katalogu `.server-manager`. Zweryfikuj możliwość odczytu kopii. Reinstaluj wyłącznie dysk systemowy.
2. Rozpakuj pakiet, przejdź do katalogu `plugin` i wykonaj `sudo bash scripts/install.sh`. Zaloguj się do Cockpita przez HTTPS na porcie 9090 z dostępem administracyjnym.
3. W sekcji **Dyski i pamięć masowa** porównaj model, rozmiar i UUID z poprzednią konfiguracją. Wybierz **Skanuj dane (RO)**. Przy nieznanym systemie plików lub brakach danych przerwij operację. Nie używaj formatowania.
4. Wybierz **Zamontuj bez formatowania** lub **Wybierz jako dysk danych**. Potwierdź punkt montowania i zapis przy starcie. Sprawdź, czy panel potwierdza prawidłowy UUID. Zachowaj oryginalny manifest przed zmianami w panelu.
5. Otwórz **Konfigurator i odzyskiwanie**. Przywrócenie metadanych nie zakłada użytkowników Samby ani nie loguje do Tailscale. Zweryfikuj te usługi osobno.
6. Panel doinstaluje brakujący Docker i Compose przy odzyskiwaniu. Dla Seafile przygotuj nginx przez **Strona startowa nginx**. Porównaj aktywne witryny, porty i domeny. Nie przejmuj obcych projektów Compose.
7. W zakładce odpowiedniej aplikacji wybierz **Odzyskaj istniejącą instalację**. Użyj zapisanych haseł i JWT. Eksport nowej instalacji generuje inne sekrety. Sprawdź wersje w manifeście, PG_VERSION oraz wersję MariaDB. Gdy brakuje zgodnej wersji, wykonaj plan migracji na kopii.
8. Sprawdź logowanie, miniatury, oryginały zdjęć, pobieranie plików, zapis dokumentu oraz dostęp LAN i Tailscale. Dopiero po weryfikacji kopii i działania usług rozważ aktualizację.

## Odzyskanie Immich bez plików projektu

1. Potwierdź, że **ten sam dysk** zawiera bibliotekę i kompletny klaster PostgreSQL. Panel rozpoznaje `immich/postgres/PG_VERSION` dla wersji 14 oraz `immich/postgres/19/PG_VERSION` dla 19. Sam plik z numerem wersji nie wystarcza. Zachowaj oryginalną kopię przed próbą uruchomienia.
2. W **Immich → Odzyskaj istniejącą instalację** sprawdź port, autostart i podpowiedzi. Jeśli nie zachowały się pliki, wpisz dotychczasowe wartości `DB_USERNAME`, `DB_DATABASE_NAME` oraz `DB_PASSWORD`. Potrzebujesz hasła bazy. Konto do oglądania zdjęć jest zapisane w bazie.
3. Stary plik `.env` możesz wskazać w rozwijanej sekcji formularza. Przeglądarka wczyta wybrane pola i porówna ścieżki. Na Macu skrót ⌘ ⇧ . pokazuje ukryte pliki. Generator ZIP w zakładce Instalacja tworzy losowe hasła dla nowych instalacji.
4. Zostaw wersję pustą, aby odczytać ostatnie wydanie z historii bazy. Po potwierdzeniu panel wygeneruje Compose, uruchomi samą bazę i sprawdzi połączenie. Wpisany numer lub kanał musi zgadzać się z historią. Przy rozbieżności wyczyść pole wersji i ponów odzyskiwanie po sprawdzeniu właściwej bazy. Panel zapisze potwierdzony numer w `.env` przed pobraniem obrazów aplikacji. Przetestuj zdjęcia i pobierz prywatny ZIP. [Przejście na v4](../README.md#działające-immich-v3-z-postgresql-14) uruchom osobno.
5. Jeśli zachował się jedynie zrzut SQL, najpierw [przywróć bazę zgodnie z instrukcją Immich](https://docs.immich.app/administration/backup-and-restore/). Formularz wymaga istniejącego klastra. Po błędzie migracji przejrzyj konsolę zadania, logi bazy oraz zawartość katalogu kopii. Nie uruchamiaj starego obrazu na zmienionym klastrze i nie usuwaj katalogów migracyjnych.

## Odzyskiwanie Seafile i OnlyOffice

Wybierz **Seafile → Odzyskaj istniejącą instalację**. Jeśli panel pokazuje oba numery wersji, pozostaw pola puste. Jeżeli brakuje jednego numeru, wpisz tylko ten z poprzedniej instalacji. Sprawdź podsumowanie przed potwierdzeniem. Wczytaj dotychczasowy plik `.env` albo podaj brakujące hasła baz i klucze JWT w formularzu.

1. Przed rozpoczęciem zabezpiecz bibliotekę, ustawienia i obie bazy na oddzielnym nośniku. Wybierz właściwy dysk bez formatowania.
2. Panel odczyta manifest i plik `.server-manager/secrets/seafile.env`. Dodatkowo sprawdzi końcówki dzienników `seahub.log`, `seafile-monitor.log` i `documentserver/docservice/out.log`. Stary monitor może wskazywać wcześniejszą poprawkę. Porównaj propozycję z poprzednią konfiguracją.
3. Obsługiwany układ obejmuje Seafile 13.0.x, OnlyOffice 8.1.0.1 lub 8.3.3, MariaDB 10.11 i PostgreSQL 15. Dla wcześniejszego Compose wpis OnlyOffice 8.1.0 build 169 odpowiada tagowi 8.1.0.1. Podaj dokładne numery, bez `latest`. Konflikt z wykrytą wersją zatrzyma zadanie.
4. Formularz wczytuje z pliku lokalne wartości `MYSQL_ROOT_PASSWORD`, `MYSQL_PASSWORD`, `SEAFILE_JWT`, `ONLYOFFICE_JWT` i `ONLYOFFICE_DB_PASSWORD`. Rozpoznaje też dokładne tagi z `SEAFILE_IMAGE` oraz `ONLYOFFICE_IMAGE`. Zachowaj poufność pliku. Hasła do kont administratorów nie zastąpią haseł baz.
5. Sprawdź host, port i autostart. Wybierz **Dalej**, sprawdź wersje i potwierdź odzyskanie. Po uruchomieniu sprawdź logowanie, dostęp do bibliotek i edycję kopii dokumentu. Pobierz prywatny ZIP. Aktualizację wykonaj osobno.
