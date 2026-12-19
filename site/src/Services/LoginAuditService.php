<?php

namespace Calibre\Services;

final class LoginAuditService
{
    // Only authentication outcomes belong here. Never pass a URL, password or token.
    public static function record(string $method, bool $success, string $username = ''): void
    {
        $ip = filter_var($_SERVER['REMOTE_ADDR'] ?? '', FILTER_VALIDATE_IP) ?: '-';
        $user = json_encode(mb_strcut(trim($username), 0, 96, 'UTF-8'), JSON_UNESCAPED_UNICODE | JSON_INVALID_UTF8_SUBSTITUTE);
        $message = sprintf('event=login method=%s result=%s user=%s ip=%s',
            $method, $success ? 'success' : 'failure', $user, $ip);

        if (str_starts_with($method, 'opds_')) {
            $path = dirname(__DIR__, 2) . '/data/opds-auth.log';
            @file_put_contents($path, '[' . gmdate(DATE_ATOM) . '] ' . $message . PHP_EOL, FILE_APPEND | LOCK_EX);
        }

        $host = trim((string) getenv('LOGIN_SYSLOG_HOST'));
        if ($host === '') {
            return;
        }

        try {
            self::send($host, $success, $message);
        } catch (\Throwable) {
            // A disabled socket transport must not block an otherwise valid login.
            error_log('[bookslib] Login syslog transport unavailable.');
        }
    }

    private static function send(string $host, bool $success, string $message): void
    {
        // Use an IP literal to avoid DNS waits during login. BSD syslog, authpriv.
        $port = filter_var(getenv('LOGIN_SYSLOG_PORT') ?: '514', FILTER_VALIDATE_INT, [
            'options' => ['min_range' => 1, 'max_range' => 65535],
        ]);
        if (!filter_var($host, FILTER_VALIDATE_IP) || $port === false) {
            error_log('[bookslib] Invalid login syslog destination.');
            return;
        }

        $address = str_contains($host, ':') ? '[' . $host . ']' : $host;
        $hostname = preg_replace('/[^a-zA-Z0-9.-]/', '-', gethostname() ?: 'localhost');
        $now = new \DateTimeImmutable();
        $packet = sprintf('<%d>%s %2d %s %s SamBooksLib: %s',
            $success ? 86 : 84, $now->format('M'), (int) $now->format('j'), $now->format('H:i:s'),
            substr($hostname, 0, 128), $message);
        $socket = @stream_socket_client("udp://{$address}:{$port}", $errno, $error, 0.2);
        if ($socket === false) {
            error_log('[bookslib] Cannot open login syslog socket.');
            return;
        }
        stream_set_blocking($socket, false);
        if (@fwrite($socket, $packet) !== strlen($packet)) {
            error_log('[bookslib] Failed to send login syslog datagram.');
        }
        fclose($socket);
    }
}
