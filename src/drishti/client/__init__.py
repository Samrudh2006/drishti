"""Our own Windows client, built piece by piece.

Nothing here is the default yet: the vendored upstream client is. Each module is
written so it imports on any OS and only touches Windows APIs when called, which
is what lets the Windows CI job exercise it while Linux CI imports it safely.
"""
