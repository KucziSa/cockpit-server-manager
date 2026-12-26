# Ograniczenia wersji z 26 grudnia 2026

## v0.4.4 — Machine Learning w Immich

Aktualizacja panelu pozostawia prywatny Compose bez zmian. Na starszym serwerze wybierz Immich → Sprawdź Machine Learning. Test ping sprawdza łączność z lokalnym ML. Pobieranie modeli, indeksowanie i wynik wyszukiwania wymagają osobnego sprawdzenia. Własne lub zdalne konfiguracje ML sprawdź ręcznie.

## v0.4.3 — Otwieranie i zapis dokumentów OnlyOffice

Aktualizator wtyczki pozostawia istniejące pliki nginx. Dla wcześniejszych konfiguracji sprawdź instrukcję w README. Kontrola trasy zapisu sprawdza plik witryny wtyczki i port 18080. Własne proxy wymaga osobnego sprawdzenia. Weryfikacja podpisu JWT i utrwalenie treści wymagają osobnego testu zapisu.

## v0.4.2 — Odzyskiwanie Seafile i OnlyOffice

Dzienniki mogą zawierać historyczne wpisy. Potwierdź numery na podstawie ostatniego używanego Compose lub kopii. Wspierany zestaw obejmuje Seafile 13.0.x, OnlyOffice 8.1.0.1 albo 8.3.3, MariaDB 10.11 i PostgreSQL 15. Dane logowania baz i klucze JWT wymagają osobnej kopii.

## v0.4.1 — Automatyczne rozpoznanie wersji Immich przy odzyskiwaniu

Historia wersji musi zawierać rozpoznawalny numer stabilnego wydania. Po przerwanej migracji schemat może wyprzedzać ostatni zapis. Formularz nie naprawia automatycznie wcześniej utworzonych kontenerów.

## v0.4.0 — Dysk systemowy i usuwanie aplikacji

Jeden wspólny wybór dla obu aplikacji. Tryb systemowy wymaga /srv na partycji / z UUID oraz ext4, XFS lub Btrfs. Zmiana wyboru pozostawia dane w starej lokalizacji. Oddzielne obrazy zależności, wolumeny i kopie odzyskiwania zajmują miejsce po usunięciu aplikacji. W trybie systemowym katalog /var/backups może być na tym samym nośniku co biblioteka. Zabezpiecz kopię na innym dysku.

## v0.3.0 — Konfigurator i migracja Immich

Migrację przetestowano na symulowanych usługach. Wymaga standardowego projektu zarządzanego lub rozpoznanego projektu v3 z pulpitu z /dev/dri, czterech działających usług i zgodnego obrazu PostgreSQL 14. Nie obejmuje importu samego SQL ani automatycznego wycofania po zmianie schematu. Zrzut poprzedzający migrację nie zawiera zdjęć. Weryfikacja zakończenia i sumy pliku nie zastępuje testu odtwarzania. Prywatny ZIP zawiera jawne hasła. Kanał v3 może zmienić wydanie w swojej serii. Wyszukiwanie aktualizacji obejmuje ostatnich 100 wydań.

## v0.2.0 — Zasilanie i czas

Jeden termin startu i jeden termin wyłączenia z niezależnym wyborem dni. Start wymaga działającego rtc0 w UTC, obsługi S5 i zasilania. Sterownik Ethernet musi obsługiwać Magic Packet. Panel nie zmienia firmware, SecureOn ani ustawień czasu. Plan chroni zadania wtyczki. Zewnętrzne programy, profile sieci i BIOS mogą zmienić zachowanie przy wyłączeniu.

1. Na Macu wykonano testy bez działającego silnika Docker i bez docelowego systemd. Testy serwisów symulują polecenia systemowe. Sprawdzenie działającego proxy na Debianie nie obejmowało aktualizacji kontenerów.
2. Automatyczna obsługa danych obejmuje jeden zweryfikowany dysk. Brakuje pełnych migracji wielodyskowych, wznawiania transferu i niezależnego przenoszenia każdej bazy. Progi dotyczą głównego dysku danych. Własne wpisy w `locations.overrides` nie przełączają stosów.
3. Nie należy wymuszać ponownej instalacji przy niezgodnych wersjach, niepełnych katalogach lub obcych kontenerach. Import JSON nie zatwierdza dysku. Wykrycie starych usług nie przenosi ich pod kontrolę wtyczki.
4. Aktualizacja Seafile i OnlyOffice korzysta z przypiętych wersji pakietu. To nie jest automatyczne wyszukiwanie najnowszych wydań tych obrazów. Przy błędzie po uruchomieniu nowej wersji sprawdź stan bazy przed próbą powrotu do wcześniejszych obrazów. Automatyczne wycofywanie migracji baz jest niedostępne.
5. Przy pierwszym uruchomieniu Seafile trzeba potwierdzić wytworzenie ustawień, dostępność adresu LAN z kontenerów, JWT i rzeczywisty zapis dokumentu przez OnlyOffice. Prawidłowy wynik testu HTTP nie potwierdza zapisu dokumentu.
6. Zrzuty SQL oraz archiwum plików są poufne. Kopia plików aktywnych usług może zmieniać się w trakcie odczytu. Brak potwierdzonego testu odtworzenia ponad 100 GB. Zachowaj też osobno prywatne pliki środowiska.
7. SSH obejmuje stan, pakiet, usługę, sesje, ustawienia efektywne i dodatkowy port. Brakuje pełnego edytora kont, kluczy, zapory oraz usuwania pakietu. Wycofanie działa przez tymczasowy timer systemd. Nie restartuj hosta podczas próby. Przycisk potwierdzenia opiera się na faktycznym teście wykonanym przez administratora.
8. Edytor portalu ma uproszczony podgląd, logo tekstowe i gotowe motywy. Własne tła graficzne i automatyczne wykrywanie dowolnych usług pozostają do dodania. Niestandardowa reguła proxy lub port 80 zajęty przez inny serwer mogą wymagać uzgodnienia z administratorem.

## Wcześniejsze projekty Compose

Obsługa dotyczy rozpoznanych plików z pulpitu. Przy zmianach w YAML, katalogach, tagach lub politykach restartu operacja może zostać zablokowana. Wcześniejsze instalacje zachowują własny autostart. Przejście na nową główną wersję i zmiana przypiętych obrazów wymagają osobnej migracji. Zapis konfiguracji przed aktualizacją nie obejmuje danych aplikacji ani baz.
