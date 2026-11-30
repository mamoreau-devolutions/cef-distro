"""Checks the SPDX document scripts/sbom.py builds from README.chromium metadata."""
import json
import os
import re
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'scripts'))
import sbom  # noqa: E402

PINS = {
    'cef_version': '156.0.31+ge603d97+chromium-156.0.8078.100',
    'cef_commit': 'e' * 40,
    'chromium_tag': '156.0.8078.100',
    'chromium_commit': 'c' * 40,
}
SPDX = {'BSD-3-Clause', 'MIT', 'Apache-2.0', 'ISC'}


def is_spdx(token):
    return token.lower() in {s.lower() for s in SPDX}


class SbomTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.license = os.path.join(self.temp.name, 'LICENSE')
        with open(self.license, 'w', encoding='utf-8') as f:
            f.write('Copyright Example. All rights reserved.')

    def tearDown(self):
        self.temp.cleanup()

    def build(self, dependencies):
        text = sbom.build_document(dependencies, PINS, 'linux-x64', 'a' * 40, 'owner/cef-distro',
                                   '2026-11-30T00:00:00Z', is_spdx)
        return json.loads(text)

    def test_document(self):
        document = self.build([
            {'Name': 'zlib', 'dir': 'third_party/zlib', 'URL': 'https://github.com/madler/zlib',
             'Version': '1.3.1', 'Revision': 'f' * 40, 'CPEPrefix': 'cpe:/a:zlib:zlib',
             'License': 'Zlib-Custom, MIT', 'License File': [self.license], 'Shipped': 'yes'},
            {'Name': 'sqlite', 'dir': 'third_party/sqlite', 'URL': 'see https://sqlite.org/ please',
             'Version': '3.50.0', 'CPEPrefix': 'cpe:2.3:a:sqlite:sqlite',
             'License': 'LicenseRef-Blessing', 'License File': [self.license], 'Shipped': 'yes'},
            {'Name': 'serde', 'dir': 'third_party/rust/serde/v1', 'URL': 'N/A', 'Version': '1.0.219',
             'License': 'Apache-2.0, MIT', 'License File': [self.license], 'Shipped': 'yes'},
            {'Name': 'serde', 'dir': 'third_party/rust/serde/v2', 'Version': 'N/A', 'Revision': 'b' * 40,
             'License': 'MIT', 'License File': [self.license], 'Shipped': 'yes'},
            {'Name': 'no license', 'dir': 'third_party/empty', 'License': '', 'License File': [], 'Shipped': 'yes'},
        ])
        self.assertEqual(document['spdxVersion'], 'SPDX-2.3')
        self.assertEqual(document['name'], 'cef-156.0.31-linux-x64')
        self.assertEqual(document['documentNamespace'],
                         'https://github.com/owner/cef-distro/spdx/cef-156.0.31-linux-x64-' + 'a' * 40)
        packages = {p['SPDXID']: p for p in document['packages']}
        self.assertEqual(len(packages), len(document['packages']), 'SPDXIDs must be unique')
        for package in document['packages']:
            for field in ('SPDXID', 'name', 'downloadLocation', 'licenseConcluded', 'licenseDeclared', 'copyrightText'):
                self.assertIn(field, package)
            self.assertRegex(package['SPDXID'], r'^SPDXRef-[A-Za-z0-9.-]+$')
        root = document['documentDescribes'][0]
        self.assertEqual(packages[root]['name'], 'cef-156.0.31-linux-x64')

        zlib = packages['SPDXRef-Package-third-party-zlib']
        self.assertEqual(zlib['versionInfo'], '1.3.1')
        self.assertEqual(zlib['externalRefs'][0]['referenceLocator'], 'cpe:/a:zlib:zlib:1.3.1')
        self.assertRegex(zlib['licenseDeclared'], r'^LicenseRef-zlib-Zlib-Custom AND MIT$')
        self.assertIn('revision ' + 'f' * 40, zlib['comment'])
        sqlite = packages['SPDXRef-Package-third-party-sqlite']
        self.assertEqual(sqlite['downloadLocation'], 'https://sqlite.org/')
        self.assertEqual(sqlite['externalRefs'][0]['referenceLocator'],
                         'cpe:2.3:a:sqlite:sqlite:3.50.0:*:*:*:*:*:*:*')
        serde = packages['SPDXRef-Package-third-party-rust-serde-v1']
        self.assertEqual(serde['downloadLocation'], 'NOASSERTION')
        self.assertEqual(serde['licenseDeclared'], 'Apache-2.0 AND MIT')
        self.assertIn({'referenceCategory': 'PACKAGE-MANAGER', 'referenceType': 'purl',
                       'referenceLocator': 'pkg:cargo/serde@1.0.219'}, serde['externalRefs'])
        serde2 = packages['SPDXRef-Package-third-party-rust-serde-v2']
        self.assertEqual(serde2['versionInfo'], 'b' * 40)
        self.assertNotIn('externalRefs', serde2)
        self.assertEqual(packages['SPDXRef-Package-third-party-empty']['licenseDeclared'], 'NOASSERTION')
        chromium = packages['SPDXRef-Package-chromium']
        self.assertEqual(chromium['externalRefs'][0]['referenceLocator'],
                         'cpe:2.3:a:google:chrome:156.0.8078.100:*:*:*:*:*:*:*')

        # Every LicenseRef used is defined with its text, and every relationship resolves.
        defined = {info['licenseId']: info for info in document['hasExtractedLicensingInfos']}
        for package in document['packages']:
            for ref in re.findall(r'LicenseRef-[A-Za-z0-9.-]+', package['licenseDeclared']):
                self.assertIn(ref, defined)
                self.assertIn('Copyright Example', defined[ref]['extractedText'])
        ids = set(packages) | {'SPDXRef-DOCUMENT'}
        for relationship in document['relationships']:
            self.assertIn(relationship['spdxElementId'], ids)
            self.assertIn(relationship['relatedSpdxElement'], ids)
        contained = {r['relatedSpdxElement'] for r in document['relationships']
                     if r['spdxElementId'] == root and r['relationshipType'] == 'CONTAINS'}
        self.assertEqual(contained, set(packages) - {root, 'SPDXRef-Package-cef-distro-patches'})

    def test_same_input_same_output(self):
        dependency = {'Name': 'a', 'dir': 'third_party/a', 'License': 'MIT', 'License File': [self.license]}
        self.assertEqual(self.build([dependency]), self.build([dict(dependency)]))

    def test_cpe(self):
        self.assertIsNone(sbom.cpe_ref('unknown', '1.0'))
        self.assertIsNone(sbom.cpe_ref('cpe:2.3:a', '1.0'))
        self.assertEqual(sbom.cpe_ref('cpe:/a:x:y:2.0', '1.0')['referenceLocator'], 'cpe:/a:x:y:2.0')
        self.assertEqual(sbom.cpe_ref('cpe:/a:x:y', 'not a version')['referenceLocator'], 'cpe:/a:x:y')
        self.assertEqual(sbom.cpe_ref('cpe:2.3:a:x:y', None)['referenceLocator'], 'cpe:2.3:a:x:y:*:*:*:*:*:*:*:*')


if __name__ == '__main__':
    unittest.main()
