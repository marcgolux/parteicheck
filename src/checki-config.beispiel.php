<?php
// Vorlage für die Serverkonfiguration von checki (KI-Chat).
// Auf dem Server speichern als: /var/www/vhosts/parteicheck.lu/private/checki-config.php
// (Ordner „private“ neben „httpdocs“, NICHT im Webordner und NIE ins Repo).
return [
    'api_key' => 'sk-ant-...',                    // API-Schlüssel aus console.anthropic.com
    'budget_monat_usd' => 30,                    // ab 100 % Pause bis Monatsende; Mail bei 80 % und 100 %
    'warn_mail' => '',                             // deine Mailadresse für die Budget-Warnungen
    // Optional, Standardwerte stehen in checki.php:
    // 'modelle' => ['einfach' => 'claude-haiku-5-5', 'mittel' => 'claude-sonnet-5-5', 'komplex' => 'claude-opus-5-5'],
    // 'fragen_pro_besucher_tag' => 20,
    // 'fragen_gesamt_tag' => 400,
    // 'pow_bits' => 16,                          // höher = mehr Rechenarbeit für Bots (und Besucher)
];
