#!/usr/bin/env python3
"""Pure preflight binding controls; no native desktop execution claim."""
import importlib.util
import json
import math
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest import mock

SPEC = importlib.util.spec_from_file_location('macos_ui_probes', Path(__file__).with_name('macos-ui-probes.py'))
gate = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(gate)


class ProbeControls(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name).resolve()
        self.repo = self.base/'source'; self.repo.mkdir()

    def cocoa(self):
        event = dict(synthetic_identity_match=True, strings_bounded=True, window_number=17,
                     key_code=45, type=10, modifier_flags=0, characters='n', characters_ignoring_modifiers='n')
        identity = dict(kind='object', queued_timestamp_hex=float.hex(64.0), observed_timestamp_hex=float.hex(64.0))
        return dict(schema=1, qualification=False, main_thread=True, session=True, on_console=True,
                    login_done=True, post_event_access=False, ax_trusted=False, window_created=True,
                    visible=True, event_ready=True, event_queued=True, own_event_delivered=True, own_close_delivered=True,
                    dispatch_count=1, view_delivery_count=1, wrong_target=False,
                    queued_event=dict(event), app_event=dict(event), view_event=dict(event),
                    observer_subclass=True, view_during_owned_dispatch=True, local_monitor_count=0, source_marker_retained=False,
                    queued_identity=dict(identity), app_identity=dict(identity), view_identity=dict(identity),
                    timestamp_controls_passed=True, timestamp_control_count=29,
                    app_unmatched=[], view_unmatched=[],
                    exception=False, cleanup_verified=True)

    def test_own_queue_success_does_not_claim_external_input_permission(self):
        result = gate.cocoa_result(json.dumps(self.cocoa()).encode())
        self.assertTrue(result['own_window_feasible'])
        self.assertFalse(result['qualification'])
        self.assertFalse(result['post_event_access'])
        self.assertFalse(result['ax_trusted'])

    def test_missing_event_or_close_is_not_feasible(self):
        for key in ('own_event_delivered', 'own_close_delivered', 'cleanup_verified', 'event_queued', 'event_ready'):
            with self.subTest(key=key):
                value = self.cocoa(); value[key] = False
                self.assertFalse(gate.cocoa_result(json.dumps(value).encode())['own_window_feasible'])

    def test_queued_event_without_app_dispatch_or_view_delivery_is_insufficient(self):
        for name, value in (('dispatch_count', 0), ('view_delivery_count', 0),
                            ('dispatch_count', True), ('view_delivery_count', 2), ('wrong_target', True),
                            ('view_during_owned_dispatch', False), ('observer_subclass', False),
                            ('timestamp_controls_passed', False), ('timestamp_control_count', 0)):
            with self.subTest(name=name, value=value):
                report = self.cocoa(); report[name] = value
                self.assertFalse(gate.cocoa_result(json.dumps(report).encode())['own_window_feasible'])

    def test_exact_synthetic_key_metadata_must_reach_app_and_view(self):
        for name in ('queued_event', 'app_event', 'view_event'):
            for key, value in (('synthetic_identity_match', False), ('window_number', 18),
                               ('key_code', 0), ('type', 11), ('modifier_flags', 1),
                               ('characters', 'a'), ('characters_ignoring_modifiers', 'a'), ('strings_bounded', False)):
                with self.subTest(name=name, key=key):
                    report = self.cocoa(); report[name][key] = value
                    self.assertFalse(gate.cocoa_result(json.dumps(report).encode())['own_window_feasible'])

    def test_synthetic_character_observations_remain_bounded(self):
        for value in ('a' * 9, '\U0001f600' * 5):
            report = self.cocoa(); report['view_event']['characters'] = value
            with self.assertRaisesRegex(ValueError, 'exceeds bound'):
                gate.cocoa_result(json.dumps(report).encode())

    def test_exact_whole_second_timestamp_identity(self):
        for value in (1.0, 64.0, float(2**32)):
            report = self.cocoa()
            for name in ('queued_identity', 'app_identity', 'view_identity'):
                report[name].update(queued_timestamp_hex=float.hex(value), observed_timestamp_hex=float.hex(value))
            for name in ('app_identity', 'view_identity'):
                report[name]['kind'] = 'timestamp_exact'
            self.assertTrue(gate.cocoa_result(json.dumps(report).encode())['own_window_feasible'])

    def test_timestamp_identity_rejects_any_rounding_fractional_source_and_invalid_times(self):
        for base, observed in ((64.0, math.nextafter(64.0, 0)), (64.0, math.nextafter(64.0, math.inf)),
                               (64.0, math.nextafter(math.nextafter(64.0, 0), 0)),
                               (64.0, math.nextafter(math.nextafter(64.0, math.inf), math.inf)),
                               (2**24, math.nextafter(float(2**24), math.inf)),
                               (64.0, math.inf), (math.inf, math.inf), (64.0, math.nan),
                               (0.0, 0.0), (-1.0, -1.0), (64.5, 64.5),
                               (101.85785270833333, 101.857852708), (2**32 + 1.0, 2**32 + 1.0)):
            queued = float.hex(float(base))
            identity = dict(kind='timestamp_exact', queued_timestamp_hex=queued,
                            observed_timestamp_hex=float.hex(observed))
            self.assertFalse(gate.event_identity_matches(identity, queued, False))

    def test_verified_marker_remains_explicit_and_time_hex_binding_cannot_change(self):
        identity = dict(kind='marker', queued_timestamp_hex=float.hex(64.0), observed_timestamp_hex=float.hex(65.0))
        self.assertFalse(gate.event_identity_matches(identity, float.hex(64.0), False))
        self.assertTrue(gate.event_identity_matches(identity, float.hex(64.0), True))
        self.assertFalse(gate.event_identity_matches(identity, float.hex(63.0), True))

    def test_unmatched_input_is_diagnostic_and_does_not_substitute_for_owned_delivery(self):
        report = self.cocoa()
        report['view_unmatched'] = [dict(published=False, type=10, window_number=17, key_code=0,
            has_reference_time=False, time_delta_seconds=0, time_delta_clamped=False)]
        self.assertTrue(gate.cocoa_result(json.dumps(report).encode())['own_window_feasible'])
        report['view_delivery_count'] = 0
        self.assertFalse(gate.cocoa_result(json.dumps(report).encode())['own_window_feasible'])

    def test_unmatched_observations_reject_strings_unknown_fields_and_excess(self):
        row = dict(published=True, type=10, window_number=17, key_code=0,
                   has_reference_time=True, time_delta_seconds=0.5, time_delta_clamped=False)
        bad = [dict(row, characters='private'), dict(row, key_code='n'), dict(row, time_delta_seconds=3601),
               dict(row, time_delta_seconds=float('nan')), dict(row, published=False)]
        for item in bad:
            report = self.cocoa(); report['app_unmatched'] = [item]
            with self.assertRaises(ValueError): gate.cocoa_result(json.dumps(report).encode())
        report = self.cocoa(); report['app_unmatched'] = [row] * 5
        with self.assertRaisesRegex(ValueError, 'count exceeds bound'):
            gate.cocoa_result(json.dumps(report).encode())

    def test_observation_flags_require_booleans(self):
        value = self.cocoa(); value['post_event_access'] = 1
        with self.assertRaises(ValueError): gate.cocoa_result(json.dumps(value).encode())
        value = self.cocoa(); del value['cleanup_verified']
        with self.assertRaises(ValueError): gate.cocoa_result(json.dumps(value).encode())

    def test_report_scope_and_bounds(self):
        value = self.cocoa(); value['qualification'] = True
        with self.assertRaises(ValueError): gate.cocoa_result(json.dumps(value).encode())
        with self.assertRaises(ValueError): gate.cocoa_result(b' ' * 8193)

    def test_lines_reject_duplicate_malformed_or_binary_observation(self):
        for raw in (b'a=b\na=c\n', b'no delimiter\n', b'a=\0bad\n', b'UPPER=value\n', b'a=\xff'):
            with self.subTest(raw=raw):
                with self.assertRaises((ValueError, UnicodeError)): gate.parse_lines(raw)

    def dependency_fixture(self):
        values = {'operations': 'passed'}
        packages = {}
        for name, module, version in (('glib', 'glib-2.0', '2.88.3'), ('cairo', 'cairo', '1.18.4'),
                                      ('harfbuzz', 'harfbuzz', '14.3.1')):
            values[name + '_header'] = version; values[name + '_runtime'] = version
            packages[module] = {'version': version}
        for name in ('glib', 'gobject', 'gio', 'cairo', 'harfbuzz', 'harfbuzz_subset'):
            values[name + '_path'] = '/declared/lib/' + name + '.dylib'
        return values, packages

    def test_dependency_header_runtime_and_pkg_version_must_agree(self):
        values, packages = self.dependency_fixture()
        encode = lambda v: ''.join(k + '=' + value + '\n' for k, value in v.items()).encode()
        self.assertTrue(gate.dependency_result(encode(values), packages)[1])
        values['glib_runtime'] = '2.90.1'
        self.assertFalse(gate.dependency_result(encode(values), packages)[1])
        values, packages = self.dependency_fixture(); packages['cairo']['version'] = '1.18.6'
        self.assertFalse(gate.dependency_result(encode(values), packages)[1])

    def test_dependency_output_requires_all_origins(self):
        values, packages = self.dependency_fixture(); del values['cairo_path']
        raw = ''.join(k + '=' + value + '\n' for k, value in values.items()).encode()
        with self.assertRaisesRegex(ValueError, 'Incomplete'): gate.dependency_result(raw, packages)

    def test_environment_drops_inherited_loader_and_compiler_overrides(self):
        with mock.patch.dict(os.environ, {'HOME': '/fixture/home', 'DYLD_LIBRARY_PATH': '/bad',
            'LD_PRELOAD': '/bad', 'PKG_CONFIG_PATH': '/bad', 'CXXFLAGS': '-bad', 'PATH': '/bad'}, clear=True):
            result = gate.environment(self.base, Path('/declared'))
            self.assertNotIn('DYLD_LIBRARY_PATH', result)
            self.assertNotIn('LD_PRELOAD', result)
            self.assertNotIn('CXXFLAGS', result)
            self.assertNotIn('PKG_CONFIG_PATH', result)
            self.assertEqual(os.environ['PATH'], '/bad')
            self.assertEqual(result['PKG_CONFIG_LIBDIR'], '/declared/lib/pkgconfig:/declared/share/pkgconfig')

    def test_sdk_metadata_is_explicit_without_rebasing_homebrew_paths(self):
        compatibility = Path('/declared/Library/Homebrew/os/mac/pkgconfig/15')
        with mock.patch.dict(os.environ, {'PKG_CONFIG_SYSROOT_DIR': '/bad', 'SDKROOT': '/bad'}, clear=True):
            actual = gate.environment(self.base, Path('/declared'), compatibility)
        self.assertEqual(actual['PKG_CONFIG_LIBDIR'],
                         '/declared/lib/pkgconfig:/declared/share/pkgconfig:' + str(compatibility))
        self.assertNotIn('PKG_CONFIG_SYSROOT_DIR', actual)
        self.assertNotIn('SDKROOT', actual)
        self.assertEqual(gate.pkg_command(Path('/declared/bin/pkg-config'), Path('/Apple SDK')),
                         [Path('/declared/bin/pkg-config'), '--define-variable=homebrew_sdkroot=/Apple SDK'])

    def test_compatibility_directory_is_observed_exactly_within_prefix(self):
        prefix = self.base/'brew'; profile = prefix/'Library/Homebrew/os/mac/pkgconfig/15'
        profile.mkdir(parents=True)
        self.assertEqual(gate.compatibility_directory('/other:' + str(profile), prefix, '15'), profile)
        for raw, root, major in ((str(profile), prefix, '14'), (str(profile), self.repo, '15'),
                                  ('/missing', prefix, '15'), (str(profile) + '\n', prefix, '15')):
            with self.subTest(raw=raw, root=root, major=major):
                with self.assertRaises(ValueError): gate.compatibility_directory(raw, root, major)
        duplicate = prefix/'Homebrew/Library/Homebrew/os/mac/pkgconfig/15'; duplicate.mkdir(parents=True)
        with self.assertRaises(ValueError): gate.compatibility_directory(str(profile) + ':' + str(duplicate), prefix, '15')

    def test_fresh_build_evidence_and_external_work_are_allowed(self):
        actual = gate.paths(self.repo/'build/evidence', self.base/'work', self.repo)
        self.assertEqual(actual, (self.repo/'build/evidence', self.base/'work'))

    def test_parent_alias_does_not_hide_overlap_or_checkout_work(self):
        alias = self.base/'alias'; alias.symlink_to(self.repo, target_is_directory=True)
        with self.assertRaises(ValueError): gate.paths(self.base/'evidence', alias/'work', self.repo)
        with self.assertRaises(ValueError): gate.paths(self.base/'work/evidence', self.base/'work', self.repo)
        with self.assertRaises(ValueError): gate.paths(alias/'docs/evidence', self.base/'work', self.repo)

    def test_existing_output_rejected(self):
        output = self.base/'evidence'; output.mkdir()
        with self.assertRaises(ValueError): gate.paths(output, self.base/'work', self.repo)

    def test_seal_records_selected_symlink_target_and_bytes(self):
        target = self.base/'file'; target.write_bytes(b'exact input')
        link = self.base/'alias'; link.symlink_to(target)
        row = gate.record(link, time.monotonic() + 2)
        self.assertEqual(row['canonical_path'], str(target))
        self.assertEqual(row['bytes'], 11)
        self.assertEqual(row, gate.record(link, time.monotonic() + 2))

    @unittest.skipUnless(hasattr(os, 'mkfifo'), 'POSIX FIFO control')
    def test_special_input_cannot_block_sealing(self):
        fifo = self.base/'fifo'; os.mkfifo(fifo)
        with self.assertRaisesRegex(ValueError, 'nonregular'): gate.record(fifo, time.monotonic() + 2)


if __name__ == '__main__':
    unittest.main()
