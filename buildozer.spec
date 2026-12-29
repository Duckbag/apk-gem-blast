[app]
title = Gem Pop
package.name = gempop
package.domain = org.example
source.dir = .
source.include_exts = py
version = 1.0
requirements = python3,pygame,openssl,certifi
orientation = landscape
fullscreen = 1
android.permissions = INTERNET
android.api = 33
android.minapi = 21
android.ndk = 25b
android.archs = arm64-v8a, armeabi-v7a
android.accept_sdk_license = True
p4a.branch = v2024.01.21
p4a.bootstrap = sdl2

[buildozer]
log_level = 2
warn_on_root = 1
