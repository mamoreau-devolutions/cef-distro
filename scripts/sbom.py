#!/usr/bin/env python3
"""Writes an SPDX 2.3 SBOM for a finished CEF build.

Chromium's own tools/licenses/licenses.py finds the third-party directories the
shipped GN target depends on and parses their README.chromium metadata, the
same discovery as its `license_file --gn-target` command. Its SPDX writer
records only names and license texts, so this script writes the document
itself and adds each dependency's version, URL, declared license and CPE.

Usage: sbom.py --src <chromium/src> --out-dir <out/Release_GN_x64>
           --gn-target //cef:libcef --target linux-x64 --pins pins.json
           --revision <commit> --repository <owner/name> --created <time>
           --output <file>
"""
import argparse
import json
import os
import re
import sys

# README.chromium fields that licenses.py does not parse by default.
EXTRA_FIELDS = ['Version', 'Revision', 'CPEPrefix']
UNKNOWN_VALUES = {'', 'n/a', 'na', 'none', 'unknown', 'latest', 'main', 'master', 'head', 'trunk', 'see below'}


def spdx_id(value):
    return re.sub(r'[^A-Za-z0-9.-]', '-', value)


def known(value):
    value = (value or '').strip()
    return value if value.lower() not in UNKNOWN_VALUES else None


def download_location(url):
    for token in re.split(r'[\s,]+', url or ''):
        if re.fullmatch(r'https?://[^\s"<>]+', token):
            return token
    return 'NOASSERTION'


def cpe_ref(prefix, version):
    """Returns an SPDX external reference for a README.chromium CPEPrefix,
    completing it with the version when the prefix has none."""
    prefix = (prefix or '').strip()
    version = version if version and re.fullmatch(r'[A-Za-z0-9._+~-]+', version) else None
    if prefix.startswith('cpe:2.3:'):
        parts = prefix.split(':')
        if len(parts) < 5:
            return None
        if len(parts) == 5 and version:
            parts.append(version)
        parts += ['*'] * (13 - len(parts))
        return {'referenceCategory': 'SECURITY', 'referenceType': 'cpe23Type', 'referenceLocator': ':'.join(parts[:13])}
    if prefix.startswith('cpe:/'):
        parts = prefix[5:].split(':')
        if len(parts) < 3:
            return None
        if len(parts) == 3 and version:
            parts.append(version)
        return {'referenceCategory': 'SECURITY', 'referenceType': 'cpe22Type', 'referenceLocator': 'cpe:/' + ':'.join(parts)}
    return None


class Document:
    def __init__(self, name, namespace, created, creators):
        self.packages = []
        self.relationships = []
        self.licenses = {}
        self.ids = set()
        self.content = {
            'spdxVersion': 'SPDX-2.3',
            'dataLicense': 'CC0-1.0',
            'SPDXID': 'SPDXRef-DOCUMENT',
            'name': name,
            'documentNamespace': namespace,
            'creationInfo': {'created': created, 'creators': creators},
        }

    def unique_id(self, base):
        candidate, number = base, 1
        while candidate.lower() in self.ids:
            number += 1
            candidate = f'{base}-{number}'
        self.ids.add(candidate.lower())
        return candidate

    def license_expression(self, value, package, license_text, is_spdx):
        """Chromium's License field lists every license that applies,
        separated by commas. Identifiers outside the SPDX list become a
        LicenseRef carrying the package's license file text."""
        terms = []
        for token in (t.strip() for t in (value or '').split(',')):
            if not token:
                continue
            if not token.startswith('LicenseRef-') and re.fullmatch(r'[A-Za-z0-9.+-]+', token) and is_spdx(token):
                terms.append(token)
                continue
            text = license_text()
            key = (token, text)
            if key not in self.licenses:
                ref = self.unique_id(spdx_id(f'LicenseRef-{package}-{token.removeprefix("LicenseRef-")}'))
                self.licenses[key] = {'licenseId': ref, 'name': token, 'extractedText': text or 'NOASSERTION'}
            terms.append(self.licenses[key]['licenseId'])
        if not terms:
            return 'NOASSERTION'
        unique = list(dict.fromkeys(terms))
        return ' AND '.join(unique) if len(unique) > 1 else unique[0]

    def add_package(self, base_id, name, *, version=None, location='NOASSERTION', homepage=None,
                    license_declared='NOASSERTION', refs=(), comment=None, purpose=None):
        package = {
            'SPDXID': self.unique_id(spdx_id(base_id)),
            'name': name,
        }
        if version:
            package['versionInfo'] = version
        package['downloadLocation'] = location
        if homepage:
            package['homepage'] = homepage
        package.update({
            'filesAnalyzed': False,
            'licenseConcluded': 'NOASSERTION',
            'licenseDeclared': license_declared,
            'copyrightText': 'NOASSERTION',
        })
        if purpose:
            package['primaryPackagePurpose'] = purpose
        if comment:
            package['comment'] = comment
        refs = [r for r in refs if r]
        if refs:
            package['externalRefs'] = refs
        self.packages.append(package)
        return package['SPDXID']

    def relate(self, element, kind, related):
        self.relationships.append({'spdxElementId': element, 'relationshipType': kind, 'relatedSpdxElement': related})

    def to_json(self):
        content = dict(self.content)
        content['documentDescribes'] = [self.packages[0]['SPDXID']]
        content['packages'] = self.packages
        content['relationships'] = [
            {'spdxElementId': 'SPDXRef-DOCUMENT', 'relationshipType': 'DESCRIBES',
             'relatedSpdxElement': self.packages[0]['SPDXID']}
        ] + self.relationships
        if self.licenses:
            content['hasExtractedLicensingInfos'] = list(self.licenses.values())
        return json.dumps(content, indent=2, ensure_ascii=False) + '\n'


def build_document(dependencies, pins, target, revision, repository, created, is_spdx):
    """dependencies: README.chromium metadata dicts as licenses.py returns
    them, each with 'dir' and absolute 'License File' paths."""
    upstream = pins['cef_version'].split('+')[0]
    name = f'cef-{upstream}-{target}'
    repository_url = f'https://github.com/{repository}'
    document = Document(
        name,
        f'{repository_url}/spdx/{name}-{revision}',
        created,
        ['Tool: cef-distro scripts/sbom.py', 'Tool: chromium tools/licenses/licenses.py'],
    )
    distribution = document.add_package(
        f'SPDXRef-Package-{name}', name, version=pins['cef_version'],
        license_declared='BSD-3-Clause', purpose='LIBRARY',
        comment=(f"CEF {pins['cef_version']} for {target}, built from the pinned CEF and Chromium sources "
                 f'with the patches of {repository_url} at {revision}. Third-party packages are those '
                 "the shipped GN target depends on, as Chromium's tools/licenses/licenses.py finds them; "
                 'some are only used to build it.'))
    cef = document.add_package(
        'SPDXRef-Package-cef', 'Chromium Embedded Framework', version=pins['cef_version'],
        location=f"git+https://bitbucket.org/chromiumembedded/cef.git@{pins['cef_commit']}",
        homepage='https://bitbucket.org/chromiumembedded/cef', license_declared='BSD-3-Clause')
    chromium = document.add_package(
        'SPDXRef-Package-chromium', 'Chromium', version=pins['chromium_tag'],
        location=f"git+https://chromium.googlesource.com/chromium/src.git@{pins['chromium_commit']}",
        homepage='https://www.chromium.org', license_declared='BSD-3-Clause',
        refs=[cpe_ref('cpe:2.3:a:google:chrome', pins['chromium_tag'])])
    patches = document.add_package(
        'SPDXRef-Package-cef-distro-patches', 'cef-distro patches', version=revision,
        location=f'git+{repository_url}.git@{revision}', homepage=repository_url,
        comment='Patches applied to CEF and Chromium before the build.')
    for element in (cef, chromium):
        document.relate(distribution, 'CONTAINS', element)
        document.relate(patches, 'PATCH_APPLIED', element)

    for metadata in sorted(dependencies, key=lambda m: (m['dir'].replace(os.sep, '/'), m['Name'].lower())):
        directory = metadata['dir'].replace(os.sep, '/')
        version = known(metadata.get('Version'))
        revision_value = known(metadata.get('Revision'))
        refs = [cpe_ref(metadata.get('CPEPrefix'), version)]
        crate = re.fullmatch(r'(?:.*/)?third_party/rust/[^/]+/v[^/]+', directory)
        if crate and version:
            refs.append({'referenceCategory': 'PACKAGE-MANAGER', 'referenceType': 'purl',
                         'referenceLocator': f"pkg:cargo/{metadata['Name']}@{version}"})

        def license_text(files=metadata.get('License File') or []):
            texts = []
            for path in files:
                try:
                    with open(path, encoding='utf-8', errors='replace') as f:
                        texts.append(f.read())
                except OSError:
                    pass
            return '\n\n'.join(texts)

        declared = document.license_expression(metadata.get('License'), metadata['Name'], license_text, is_spdx)
        comment = f'From {directory}'
        if version and revision_value:
            comment += f' at revision {revision_value}'
        package = document.add_package(
            f'SPDXRef-Package-{directory}', metadata['Name'], version=version or revision_value,
            location=download_location(metadata.get('URL')),
            homepage=None, license_declared=declared, refs=refs, comment=comment)
        document.relate(distribution, 'CONTAINS', package)
    return document.to_json()


def discover(src, out_dir, gn_target):
    """Returns the shipped README.chromium metadata of every third-party
    directory gn_target depends on, using Chromium's licenses.py."""
    sys.path.insert(0, os.path.join(src, 'tools', 'licenses'))
    import licenses  # pylint: disable=import-error,import-outside-toplevel

    directories = licenses.FindThirdPartyDeps(out_dir, gn_target, src)
    if not directories:
        raise RuntimeError(f'No third-party dependencies found for {gn_target}')
    dependencies, problems = [], []
    for directory in directories:
        try:
            metadatas, errors = licenses.ParseDir(
                directory, src, require_license_file=True,
                optional_keys=list(licenses.OPTIONAL_FIELDS) + EXTRA_FIELDS)
        except licenses.LicenseError as error:
            problems.append(str(error).strip())
            continue
        problems += [e.strip() for e in errors]
        for metadata in metadatas:
            if metadata.get('Shipped') == licenses.NO:
                continue
            metadata['dir'] = directory
            dependencies.append(metadata)
    allowlist = licenses.depot_tools_allowlist

    def is_spdx(token):
        return allowlist.is_allowed_spdx_license(token) or allowlist.is_open_source_license(token)

    return dependencies, problems, is_spdx


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    for name in ('src', 'out-dir', 'gn-target', 'target', 'pins', 'revision', 'repository', 'created', 'output'):
        parser.add_argument(f'--{name}', required=True)
    args = parser.parse_args()
    src = os.path.abspath(args.src)
    with open(args.pins, encoding='utf-8') as f:
        pins = json.load(f)
    dependencies, problems, is_spdx = discover(src, os.path.abspath(args.out_dir), args.gn_target)
    for problem in problems:
        print(f'Skipped by licenses.py: {problem}')
    document = build_document(dependencies, pins, args.target, args.revision, args.repository, args.created, is_spdx)
    with open(args.output, 'w', encoding='utf-8', newline='\n') as f:
        f.write(document)
    content = json.loads(document)
    print(f"Wrote {args.output}: {len(content['packages'])} packages, "
          f"{sum('versionInfo' in p for p in content['packages'])} with a version, "
          f"{sum(any(r['referenceCategory'] == 'SECURITY' for r in p.get('externalRefs', [])) for p in content['packages'])} with a CPE, "
          f'{len(problems)} metadata problems skipped')


if __name__ == '__main__':
    main()
