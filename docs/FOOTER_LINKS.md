# Footer links

The footer is the same on every page, signed in or signed out. It always shows **Get help** and **Cookies**.

Two more links are behind feature flags, because the content of their pages has to be approved first:

| Link | Setting | Default |
|---|---|---|
| Accessibility statement | `FOOTER_ACCESSIBILITY_STATEMENT_ENABLED` | off |
| Privacy notice | `FOOTER_PRIVACY_NOTICE_ENABLED` | off |

Each setting is read from an environment variable of the same name. Set it to `True` to show the link; leave it unset,
or set it to `False`, to hide it. The two are independent, so each link can be switched on as soon as its page is ready.

**Both links must be switched on before public beta.**

A flag only hides the link in the footer. The page itself stays at its address.

The links and their order are listed once, in `FOOTER_LINKS` in `webcaf/webcaf/templatetags/layout_tags.py`.
