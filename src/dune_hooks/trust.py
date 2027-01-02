"""Release source and trust anchors. Reviewed and shipped with the source, never downloaded.

ROOTS stays empty until the owner decides the production signer. An empty tuple
keeps online and bundle upgrades closed. There is deliberately no environment
variable, option or file that can add a root. Test builds replace this module,
and tools/release refuses to call such a build official.
"""
PURPOSE = 'official'
REPOSITORY = 'GammaHH/Dune-Agent-Hooks'
API = 'https://api.github.com'
# Every request and every redirect must stay on one of these origins.
ORIGINS = ('https://api.github.com', 'https://github.com', 'https://objects.githubusercontent.com',
           'https://release-assets.githubusercontent.com')
NAMESPACE = 'dune-release'
# (signer identity, 'ssh-ed25519 <base64>'), current key first, next key second.
ROOTS = ()
# Identities already used for other bytes. They can never name an official release.
RESERVED = ('0.3.0-rc.4', '0.4.0-rc.1')
