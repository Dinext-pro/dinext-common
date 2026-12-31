"""Regression tests for lifecycle bypasses and stale/skipped evidence."""
import json
import unittest
from base64 import b64encode
from pathlib import Path
from unittest.mock import Mock, patch
from development_policy import Rejected, validate_route, validate_checks, needs_acceptance, current_checks, inspect_pr


def pr(source, target, foreign=False):
    return {'head': {'ref': source, 'repo': {'full_name': 'outsider/app' if foreign else 'Dinext-pro/app'}},
            'base': {'ref': target, 'repo': {'full_name': 'Dinext-pro/app'}}}


def check(name, conclusion='success', app=15368):
    return {'name': name, 'status': 'completed', 'conclusion': conclusion, 'app': {'id': app}}


OWN = {'own': True, 'executed_checks': ['App unit tests']}
FORK = {'own': False, 'branches': ['dinext/main/v3'], 'legacy_branches': ['main/v3'], 'executed_checks': []}


class PolicyTests(unittest.TestCase):
    def test_edi_runs_frappe_tests_and_uses_the_own_app_route(self):
        registry = json.loads(Path(__file__).with_name('development-repositories.json').read_text())
        catalog = json.loads(Path(__file__).with_name('public-apps.json').read_text())
        policy = registry['dinext-edi']
        self.assertEqual(policy['mode'], 'frappe-app')
        self.assertEqual(policy['executed_checks'], ['App unit tests'])
        self.assertEqual(catalog['dinext_edi']['dependencies'], ['dinext_common'])
        validate_route(pr('feature/diadoc-transport', 'develop'), policy, False)
        with self.assertRaises(Rejected):
            validate_route(pr('feature/diadoc-transport', 'main'), policy, False)

    def test_portal_is_an_independent_first_party_frappe_application(self):
        registry = json.loads(Path(__file__).with_name('development-repositories.json').read_text())
        policy = registry['dinext-portal']
        self.assertEqual(policy['mode'], 'frappe-app')
        self.assertTrue(policy['own'])
        self.assertIn('App unit tests', policy['executed_checks'])
        validate_route(pr('feature/cabinets', 'develop'), policy, False)
        with self.assertRaises(Rejected):
            validate_route(pr('feature/cabinets', 'main'), policy, False)

    def test_document_management_uses_the_supported_v15_integration_line(self):
        registry = json.loads(Path(__file__).with_name('development-repositories.json').read_text())
        policy = registry['frappe-document-management']
        validate_route(pr('dinext/feature/z9603-document-management', 'dinext/main/v15'), policy, False)
        with self.assertRaises(Rejected):
            validate_route(pr('dinext/feature/z9603-document-management', 'main'), policy, False)
        self.assertEqual(
            set(policy['executed_checks']),
            {'App unit tests', 'Compatibility acceptance', 'Cypress acceptance'},
        )

    def test_project_integration_requires_server_and_desktop_contract_checks(self):
        registry = json.loads(Path(__file__).with_name('development-repositories.json').read_text())
        integration = registry.get('dinext-ms-project')
        self.assertIsNotNone(integration, 'Project integration needs a reviewed policy profile')
        validate_route(pr('feat/dinext_ms_project', 'develop'), integration, False)
        paths = ['dinext_msproject/exchange.py']
        self.assertEqual(
            validate_checks(paths, integration, [check('App unit tests')]),
            ['Desktop contract tests must execute successfully (not skip)'],
        )
        self.assertEqual(
            validate_checks(paths, integration, [check('App unit tests'), check('Desktop contract tests')]),
            [],
        )

    def test_project_integration_is_available_to_the_bench_runner(self):
        catalog = json.loads(Path(__file__).with_name('public-apps.json').read_text())
        integration = catalog['dinext_msproject']
        self.assertEqual(integration['repository'], 'https://github.com/Dinext-pro/dinext-ms-project.git')
        self.assertEqual(integration['branch'], 'main')
        self.assertEqual(integration['dependencies'], ['erpnext'])

    def test_feature_to_develop(self):
        validate_route(pr('feature/codex-controls', 'develop'), OWN, False)

    def test_foreign_feature_can_be_reviewed(self):
        validate_route(pr('feature/ui', 'develop', True), OWN, False)

    def test_release_name_without_develop_is_rejected(self):
        with self.assertRaises(Rejected):
            validate_route(pr('release/26.10', 'main'), OWN, False)

    def test_accepted_selective_release_is_admitted(self):
        validate_route(pr('release/26.10', 'main'), OWN, True)

    def test_hotfix_shortcut_rejected_even_if_accepted(self):
        with self.assertRaises(Rejected):
            validate_route(pr('hotfix/urgent', 'main'), OWN, True)

    def test_foreign_release_rejected(self):
        with self.assertRaises(Rejected):
            validate_route(pr('release/26.10', 'main', True), OWN, True)

    def test_develop_to_release(self):
        validate_route(pr('develop', 'release/26.10'), OWN, True)

    def test_feature_to_release_rejected(self):
        with self.assertRaises(Rejected):
            validate_route(pr('feature/test', 'release/26.10'), OWN, True)

    def test_frozen_branch_rejected(self):
        with self.assertRaises(Rejected):
            validate_route(pr('develope', 'develop'), OWN, True)

    def test_fork_does_not_require_develop(self):
        validate_route(pr('dinext/upgrade/3.0', 'dinext/main/v3'), FORK, False)

    def test_wrong_fork_target_rejected(self):
        with self.assertRaises(Rejected):
            validate_route(pr('upgrade/3.0', 'vendor/v3'), FORK, False)

    def test_docs_do_not_require_browser(self):
        self.assertEqual(needs_acceptance(['README.md', 'README.ru.md', '.github/workflows/ci.yml'], True), (False, False))

    def test_dms_requires_repository_checks_and_acceptance(self):
        registry = json.loads(Path(__file__).with_name('development-repositories.json').read_text())
        policy = registry['dinext-dms']
        paths = ['README.md']
        repository_checks = check('Validation / Repository checks')
        acceptance = check('Acceptance / Cypress acceptance')

        self.assertTrue(validate_checks(paths, policy, [repository_checks]))
        self.assertTrue(validate_checks(paths, policy, [acceptance]))
        self.assertTrue(validate_checks(
            paths, policy, [repository_checks, check('Acceptance / Cypress acceptance', 'skipped')]))
        self.assertEqual(validate_checks(paths, policy, [repository_checks, acceptance]), [])

    def test_ui_requires_cypress(self):
        self.assertIn('Cypress', validate_checks(['app/public/js/form.js'], OWN, [check('App unit tests')])[0])

    def test_doctype_json_is_ui(self):
        self.assertTrue(needs_acceptance(['app/doctype/item/item.json'], True)[0])

    def test_fixture_client_script_is_ui(self):
        self.assertTrue(needs_acceptance(['app/fixtures/client_script.json'], True)[0])

    def test_skipped_unit_is_not_success(self):
        self.assertTrue(validate_checks(['README.md'], OWN, [check('App unit tests', 'skipped')]))

    def test_untrusted_app_cannot_attest(self):
        self.assertTrue(validate_checks(['app/public/js/form.js'], OWN, [check('App unit tests'), check('Cypress acceptance', app=1)]))

    def test_external_code_requires_compatibility(self):
        self.assertIn('Compatibility', validate_checks(['app/api.py'], FORK, [])[0])

    def test_matching_browser_and_compatibility_pass(self):
        self.assertEqual(validate_checks(['app/public/js/form.js'], FORK,
            [check('Acceptance / Cypress acceptance'), check('Compatibility acceptance')]), [])

    def test_stale_revision_does_not_attest(self):
        old = {**check('Cypress acceptance'), 'id': 10, 'head_sha': 'old'}
        self.assertEqual(current_checks([old], ['current', 'current-merge']), [])

    def test_latest_failure_replaces_old_success(self):
        old = {**check('Cypress acceptance'), 'id': 10, 'head_sha': 'current'}
        new = {**check('Cypress acceptance', 'failure'), 'id': 11, 'head_sha': 'current'}
        self.assertEqual(current_checks([new, old], ['current']), [new])

    def test_latest_acceptance_result_wins_across_workflow_job_names(self):
        paths = ['app/public/js/form.js']
        for label in ('Cypress acceptance', 'Compatibility acceptance'):
            other = 'Compatibility acceptance' if label == 'Cypress acceptance' else 'Cypress acceptance'
            passing_other = {**check(other), 'id': 12, 'head_sha': 'head'}
            for old_name, new_name in ((label, 'Acceptance / ' + label), ('Acceptance / ' + label, label)):
                old = {**check(old_name), 'id': 10, 'head_sha': 'head'}
                for status, conclusion in (('completed', 'failure'), ('completed', 'skipped'), ('in_progress', None)):
                    with self.subTest(label=label, old_name=old_name, status=status, conclusion=conclusion):
                        latest = {**check(new_name, conclusion), 'id': 11, 'head_sha': 'merge', 'status': status}
                        evidence = current_checks([latest, old, passing_other], ['head', 'merge'])
                        self.assertEqual(validate_checks(paths, FORK, evidence), [label + ' for this PR revision'])

    def test_latest_acceptance_does_not_use_unrelated_checks(self):
        passing = {**check('Acceptance / Cypress acceptance'), 'id': 10, 'head_sha': 'merge'}
        stale = {**check('Cypress acceptance', 'failure'), 'id': 11, 'head_sha': 'stale'}
        untrusted = {**check('Cypress acceptance', 'failure', app=42), 'id': 12, 'head_sha': 'head'}
        unrelated = {**check('Acceptance / App unit tests'), 'id': 13, 'head_sha': 'head'}
        required_unit = {**check('App unit tests'), 'id': 14, 'head_sha': 'head'}
        evidence = current_checks([passing, stale, untrusted, unrelated, required_unit], ['head', 'merge'])
        self.assertEqual(validate_checks(['app/public/js/form.js'], OWN, evidence), [])
        self.assertIn(unrelated, evidence)
        self.assertIn(required_unit, evidence)

    def test_current_merge_evidence_is_accepted(self):
        merged = {**check('Cypress acceptance'), 'id': 11, 'head_sha': 'current-merge'}
        self.assertEqual(current_checks([merged], ['current', 'current-merge']), [merged])


    def test_external_patch_branch_remains_allowed(self):
        validate_route(pr('patch-1', 'dinext/main/v3', True), FORK, False)

    def test_internal_head_requires_prefix(self):
        with self.assertRaises(Rejected):
            validate_route(pr('feature/task', 'dinext/main/v3'), FORK, False)

    def test_double_prefix_rejected(self):
        with self.assertRaises(Rejected):
            validate_route(pr('dinext/dinext/feature/task', 'dinext/main/v3'), FORK, False)

    def test_unregistered_major_and_vendor_rejected(self):
        for target in ('dinext/main/v99', 'dinext/vendor/v3', 'dinext/main/v3/extra'):
            with self.subTest(target=target), self.assertRaises(Rejected):
                validate_route(pr('dinext/feature/task', target), FORK, False)

    def test_prefixed_frozen_branch_rejected(self):
        with self.assertRaises(Rejected):
            validate_route(pr('dinext/develope', 'dinext/main/v3'), FORK, False)

    def test_legacy_allowed_only_before_repository_transition(self):
        proposal = pr('dinext/feature/task', 'main/v3')
        proposal['base']['repo']['default_branch'] = 'main/v3'
        validate_route(proposal, FORK, False)
        proposal['base']['repo']['default_branch'] = 'dinext/main/v3'
        with self.assertRaises(Rejected):
            validate_route(proposal, FORK, False)

    def test_prefix_does_not_waive_runtime_or_ui_evidence(self):
        for label in ('Compatibility acceptance', 'Cypress acceptance'):
            evidence = [check('Compatibility acceptance'), check('Cypress acceptance')]
            for c in evidence:
                if c['name'] == label:
                    c['conclusion'] = 'skipped'
            self.assertTrue(validate_checks(['app/public/js/form.js'], FORK, evidence))


class AdmissionTests(unittest.TestCase):
    pr_path = '/repos/Dinext-pro/app/pulls/6'
    current_checks_path = '/repos/Dinext-pro/app/commits/head/check-runs'
    config_path = '/repos/Dinext-pro/app/contents/.github/dinext-ci.json?ref=head'

    def setUp(self):
        self.api = Mock()
        self.api.request.side_effect = self.request
        self.api.pages.side_effect = self.pages
        self.statuses = []
        self.policy = {**FORK, 'mode': 'repository', 'frontend_tests': False,
                       'executed_checks': ['Repository checks']}
        self.proposal = pr('dinext/upgrade/3.0', 'dinext/main/v3')
        self.proposal.update(state='open', changed_files=3421)
        self.proposal['head']['sha'] = 'head'
        self.checks = [
            {**check('Validation / Repository checks'), 'id': 1, 'head_sha': 'head'},
            {**check('Compatibility acceptance'), 'id': 2, 'head_sha': 'head'},
            {**check('Cypress acceptance'), 'id': 3, 'head_sha': 'head'},
        ]
        self.files = None

    def request(self, method, path, data=None):
        if method == 'POST':
            self.assertEqual(path, '/repos/Dinext-pro/app/statuses/head')
            self.statuses.append(data['state'])
        elif path == self.pr_path:
            return self.proposal
        elif path == self.config_path:
            return {'content': b64encode(b'{"mode": "repository", "frontend_tests": false}')}
        else:
            self.fail(f'Unexpected API request: {method} {path}')

    def pages(self, path, key=None):
        if path == self.current_checks_path:
            self.assertEqual(key, 'check_runs')
            return self.checks
        self.assertEqual(path, self.pr_path + '/files')
        if self.files is None:
            raise Rejected('Pagination limit exceeded; no partial validation')
        return [{'filename': name} for name in self.files]

    def inspect(self):
        with patch.dict('os.environ', GITHUB_SERVER_URL='https://github.com', GITHUB_RUN_ID='1'):
            inspect_pr(self.api, 'Dinext-pro/app', 6, {'app': self.policy})

    def test_complete_current_evidence_admits_pr_without_file_listing(self):
        self.inspect()
        self.api.pages.assert_called_once_with(self.current_checks_path, 'check_runs')
        self.assertEqual(self.statuses, ['pending', 'success'])

    def test_newer_failed_check_still_blocks_pr_without_file_listing(self):
        self.checks.append({**check('Acceptance / Cypress acceptance', 'failure'), 'id': 4, 'head_sha': 'head'})
        with self.assertRaisesRegex(Rejected, 'Pagination limit exceeded'):
            self.inspect()
        self.assertEqual(self.statuses, ['pending', 'failure'])

    def test_documentation_pr_uses_file_listing_when_acceptance_did_not_run(self):
        self.proposal['changed_files'] = 1
        self.files = ['README.md']
        self.checks = self.checks[:1]
        self.inspect()
        self.api.pages.assert_any_call(self.pr_path + '/files')
        self.assertEqual(self.statuses, ['pending', 'success'])


if __name__ == '__main__':
    unittest.main()
