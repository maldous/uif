"""Archived fixtures only. Runtime enrollment comes from verified original bindings."""
_REGISTERED_SOURCES = {
    "uif": ("UIF-1648", "01ad5e63-66a2-4ccb-a884-ea210fd38faa",
            "ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0", "maldous/uif", 1447590493),
    "cix-public": ("UIF-1647", "0e5dd4f5-5779-402e-a5e3-f93adb963cd7",
                   "9015ca89-b012-4b29-98f9-dbc17c9b8eb6", "cix-project/cix", 1404986815),
    "anqr": ("UIF-1646", "5f8ec101-755a-41ae-b9ec-162d1a099c19",
             "e780fce4-7412-4060-90bc-68b1fc000502", "maldous/anqr-v3", 1355302295),
    "anqr-1586": ("UIF-1586","21129456-3a5c-4f0e-8b96-74d36997139f","e780fce4-7412-4060-90bc-68b1fc000502","maldous/anqr-v3",1355302295),
    "anqr-1527": ("UIF-1527","93afa97c-3176-4d9e-af26-908e29f8f9eb","e780fce4-7412-4060-90bc-68b1fc000502","maldous/anqr-v3",1355302295),
    "cloud-source": ("UIF-1653","38952c5c-6764-445b-b7a6-aa926b5f2074","b434235f-cc3f-4077-b031-1ff52d7b63cf","maldous/aldous-info-platform",1455889950),
    "cloud": ("UIF-1562", "4300b780-561f-4916-925a-0b34f74f9e7e",
              "b434235f-cc3f-4077-b031-1ff52d7b63cf", "maldous/aldous-info-platform", 1455889950),
    "offmenu": ("UIF-1614", "cefa6f67-3694-4bf6-b7bf-2bddc4c8fa9e",
                "ce60c1ab-a732-4a71-8471-14c9dc393886", "maldous/offmenu", 1416253963),
    "cq": ("UIF-1640", "293159af-e805-4b53-b67d-7c6f81b8bbb0",
           "98c8070a-2fb0-438c-9358-634064bf3cca", "maldous/CircularQuay", 1444116753),
}
_PUBLIC_TRANSPORTS={"anqr":"anqr","anqr-1586":"anqr","anqr-1527":"anqr","cix-public":"cix-public","cloud-source":"cloud"}
_CACHED_PUBLIC_PROJECT_SLUGS={"anqr":"d89f5658aa84","anqr-1586":"d89f5658aa84","anqr-1527":"d89f5658aa84","cix-public":"36ab0f59f007","cloud-source":"8f2fed722b90"}
_PUBLIC_SOURCE_PATHS = {
    "cix-public": frozenset(("rust/cix-native/Makefile",)),
    "anqr": frozenset(("src/capabilities/distribution/mcpdelivery.ts",
                       "tests/conformance/distribution/mcpdelivery.conformance.test.ts")),
    "anqr-1586": frozenset(("src/capabilities/analysis/qrdecoding.ts","tests/conformance/analysis/qrdecoding.conformance.test.ts")),
    "anqr-1527": frozenset(("docs/reference/delivery-models.md","tests/conformance/distribution/mcpdelivery.conformance.test.ts")),
    "cloud-source": frozenset(("scripts/check-export.py","scripts/test_check_export.py")),
    "offmenu": frozenset(("scripts/mobile-preflight.mjs", "tests/web/mobile-preflight.test.mjs")),
}
_PUBLIC_OWNER_ROUTES = {
    "cix-public": "CIX independent source review and protected checks",
    "anqr": "ANQR pinned source qualification and existing source owner",
    "anqr-1586": "ANQR pinned source qualification and existing source owner",
    "anqr-1527": "ANQR pinned source qualification and existing source owner",
    "cloud-source": "Cloud existing source owner and pinned source checks",
    "offmenu": "OffMenu incumbent authenticated connector owner/Controller",
    "cloud": "Cloud source owner; separate scoped issue",
    "cq": "CircularQuay existing protected bootstrap only",
}

def with_archived_bindings(module):
    for key in ("_REGISTERED_SOURCES", "_PUBLIC_TRANSPORTS", "_CACHED_PUBLIC_PROJECT_SLUGS",
                "_PUBLIC_SOURCE_PATHS", "_PUBLIC_OWNER_ROUTES"):
        module[key].update(globals()[key])
    module["_BOUND_ROUTE_KEYS"].update({key: "anqr-next" if key.startswith("anqr-")
        else "cloud" if key=="cloud-source" else key for key in _REGISTERED_SOURCES})
    # Archived transport tests inject private enrollment only while resolving
    # their module. This is not a dispatchable original or a production policy.
    from unittest.mock import patch
    transport=module["public_transport"]
    def installed(selected, **kw):
        if selected not in _PUBLIC_TRANSPORTS:
            return transport(selected, **kw)
        route=_PUBLIC_TRANSPORTS[selected]+"-general"
        issue=_REGISTERED_SOURCES[selected][0]
        binding={"identifier":issue,"branch_name":"feature/"+issue.lower()+"-test","route":{"key":route}}
        with patch.dict(module["_GENERIC_ORIGINALS"],{selected:binding}):
            return transport(selected, **kw)
    transport.__globals__["public_transport"]=module["public_transport"]=installed
    return module
