<?php

namespace Calibre\Services;

use Calibre\ScanService;
use Calibre\Support\Lang;

final class CsrfService
{
    public static function token(): string
    {
        if (session_status() !== PHP_SESSION_ACTIVE) {
            session_start();
        }

        return $_SESSION['csrf_token'] ??= bin2hex(random_bytes(32));
    }

    public static function guard(array $server, array $post, bool $postOnly = false, bool $json = false): void
    {
        $method = strtoupper((string) ($server['REQUEST_METHOD'] ?? 'GET'));
        if (!$postOnly && in_array($method, ['GET', 'HEAD'], true)) {
            return;
        }

        if ($method !== 'POST') {
            header('Allow: ' . ($postOnly ? 'POST' : 'GET, HEAD, POST'));
            $status = 405;
            $message = Lang::t('error.method_not_allowed');
        } else {
            $provided = $server['HTTP_X_CSRF_TOKEN'] ?? $post['csrf_token'] ?? null;
            if (is_string($provided) && hash_equals(self::token(), $provided) && self::sameOrigin($server)) {
                return;
            }
            $status = 403;
            $message = Lang::t('error.csrf_invalid');
        }

        http_response_code($status);
        header('Cache-Control: no-store');
        if ($json || str_contains((string) ($server['HTTP_ACCEPT'] ?? ''), 'application/json')) {
            header('Content-Type: application/json; charset=UTF-8');
            echo json_encode(['ok' => false, 'error' => $message], JSON_UNESCAPED_UNICODE);
        } else {
            header('Content-Type: text/html; charset=UTF-8');
            echo '<!doctype html><meta charset="utf-8"><p>' . htmlspecialchars($message, ENT_QUOTES, 'UTF-8') . '</p>';
        }
        exit;
    }

    private static function sameOrigin(array $server): bool
    {
        $source = trim((string) ($server['HTTP_ORIGIN'] ?? ''));
        if ($source === '') {
            $source = trim((string) ($server['HTTP_REFERER'] ?? ''));
        }
        if ($source === '') {
            // Some readers strip both headers. The session token is still mandatory.
            return ($server['HTTP_SEC_FETCH_SITE'] ?? '') !== 'cross-site';
        }

        $origin = self::origin($source);
        if ($origin === null) {
            return false;
        }

        $https = !empty($server['HTTPS']) && strtolower((string) $server['HTTPS']) !== 'off';
        $direct = ($https ? 'https://' : 'http://') . ($server['HTTP_HOST'] ?? '');
        if ($origin === self::origin($direct)) {
            return true;
        }

        // A TLS-terminating reverse proxy may use HTTP or another host internally.
        $config = ScanService::loadConfig(dirname(__DIR__, 2));
        $base = ScanService::readSetting($config, ['BOOKS_SITE_BASE_URL', 'SITE_BASE_URL'], 'SITE_BASE_URL');
        return $origin === self::origin((string) $base);
    }

    private static function origin(string $url): ?array
    {
        $parts = parse_url($url);
        $scheme = strtolower($parts['scheme'] ?? '');
        if (!in_array($scheme, ['http', 'https'], true) || empty($parts['host']) || isset($parts['user'])) {
            return null;
        }

        return [$scheme, strtolower($parts['host']), $parts['port'] ?? ($scheme === 'https' ? 443 : 80)];
    }
}
