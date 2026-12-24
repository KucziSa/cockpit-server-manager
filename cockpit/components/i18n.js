/**
 * Internationalization layer (Polish default, extensible to additional locales).
 */
const LOCALES = {
  pl: {
    sections: {
      overview: { title: 'Przegląd serwera', subtitle: 'Stan zasobów, dysku danych i kluczowych usług.' },
      installation: {title:'Instalacja',subtitle:'Instrukcja, pliki Compose i ustawienia nowej maszyny.'},
      wizard: { title: 'Konfigurator i odzyskiwanie', subtitle: 'Pierwsze uruchomienie, import istniejących usług lub odzyskiwanie po reinstalacji Debiana.' },
      storage: { title: 'Dyski i pamięć masowa', subtitle: 'Bezpieczne zarządzanie dyskami po UUID, ochrona Mount Guard i dane SMART.' },
      apps: { title: 'Aplikacje', subtitle: 'Immich oraz Seafile + OnlyOffice z niezależnym autostartem i kontrolą zdrowia.' },
      immich: { title: 'Immich', subtitle: 'Zdjęcia i filmy · Instalacja, aktualizacje i logi' },
      seafile: { title: 'Seafile', subtitle: 'Pliki i dokumenty · Seafile, OnlyOffice i ich kontenery' },
      docker: { title: 'Kontenery Docker', subtitle: 'Silnik Docker, grupy kontenerów aplikacji, zużycie zasobów i logi.' },
      samba: { title: 'Samba i użytkownicy', subtitle: 'Natywna usługa SMB, role użytkowników bez sudo i udziały sieciowe.' },
      tailscale: { title: 'Tailscale', subtitle: 'Prywatna sieć tailnet, MagicDNS oraz menedżer usług Tailscale Serve.' },
      ssh: { title: 'SSH', subtitle: 'Dostęp do serwera, porty, połączenia i dziennik OpenSSH.' },
      dashboard: { title: 'Strona startowa nginx', subtitle: 'Konfigurator strony powitalnej z dynamicznymi adresami LAN i Tailscale.' },
      power: { title: 'Zasilanie i czas', subtitle: 'Harmonogram włączania i wyłączania serwera oraz Wake on LAN.' },
      system: { title: 'Ustawienia systemowe', subtitle: 'Tryb uruchamiania GUI/CLI, przycisk zasilania oraz informacje o hoście.' },
      updates: { title: 'Aktualizacje i kopie zapasowe', subtitle: 'Bezpieczne aktualizacje aplikacji oraz strumieniowe kopie zapasowe >100 GB.' },
      diagnostics: { title: 'Diagnostyka i logi', subtitle: 'Kompleksowy test zdrowia systemu, integracja OnlyOffice i dziennik zadań.' },
    },
    appStates: {
      not_installed_clean: 'Niezainstalowana',
      not_installed_data_found: 'Wykryto istniejące dane',
      running: 'Działa',
      stopped: 'Zatrzymana',
      partial: 'Stan częściowy',
      recovery_needed: 'Wymaga odzyskania',
      migration_needed: 'Wymaga migracji',
      repair_needed: 'Wymaga naprawy',
      storage_unavailable: 'Brak dysku danych',
    },
    roles: {
      share_admin: 'Administrator udziałów (bez sudo)',
      rw: 'Odczyt i zapis (RW)',
      ro: 'Tylko do odczytu (RO)',
      custom: 'Dostęp niestandardowy',
    },
  },
};

let currentLocale = 'pl';

export function setLocale(locale) {
  if (LOCALES[locale]) currentLocale = locale;
}

export function t(path, fallback = '') {
  const parts = path.split('.');
  let node = LOCALES[currentLocale];
  for (const part of parts) {
    if (node && typeof node === 'object' && part in node) {
      node = node[part];
    } else {
      return fallback || path;
    }
  }
  return typeof node === 'string' ? node : fallback || path;
}
