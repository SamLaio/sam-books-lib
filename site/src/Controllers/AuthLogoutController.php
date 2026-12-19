<?php

namespace Calibre\Controllers;

use Calibre\Services\CsrfService;
use Calibre\Services\AuthService;

final class AuthLogoutController
{
    private AuthService $authService;

    public function __construct(string $appRoot, ?AuthService $authService = null)
    {
        $root = rtrim($appRoot, DIRECTORY_SEPARATOR);
        $this->authService = $authService ?? new AuthService($root);
    }

    public function handle(array $server, array $post): void
    {
        CsrfService::guard($server, $post, postOnly: true);

        if ($this->authService->isEnabled()) {
            $this->authService->logout();
        }

        header('Location: login.php', true, 302);
        exit;
    }
}
