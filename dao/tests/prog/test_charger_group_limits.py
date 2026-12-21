"""Isolated regression tests for physical EV chargers and phase limits."""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from mip import BINARY, HIGHS, Model, OptimizationStatus

from dao.prog.config.models.devices.charger import ChargerConfig, ChargerGroupConfig
from dao.prog.config.models.devices.ev import EVConfig
from dao.prog.config.versions.v0 import ConfigurationV0
from dao.prog.config.versions.v2 import ConfigurationV2
from dao.prog.charger_group_limits import add_charger_group_limits


def physical_charger(name, group='peblar', mapping=None, phase='L1', max_amp=16):
    return ChargerConfig.model_validate({
        'id': name,
        'group': group,
        'max_current': max_amp,
        'phase_mapping': mapping or ['L1', 'L2', 'L3'],
        'single_phase_terminal': phase,
    })


def charging_group(name='peblar', limit=(25, 25, 25)):
    return ChargerGroupConfig.model_validate({
        'name': name,
        'max_current_per_phase': limit,
    })


def stage_model(groups=None, chargers=None, assignments=None,
                phase_counts=(3, 1), amps=(16, 16), forced=(1, 1), intervals=1):
    groups = groups if groups is not None else [charging_group()]
    chargers = chargers if chargers is not None else [
        physical_charger('renault'), physical_charger('passat')
    ]
    assignments = assignments if assignments is not None else ['renault', 'passat']
    model = Model(solver_name=HIGHS)
    model.threads = 1
    model.verbose = 0
    stages = []
    stage_on = []
    for ev_index, amp in enumerate(amps):
        stages.append([{'ampere': 0}, {'ampere': amp}])
        off_vars = []
        on_vars = []
        for period in range(intervals):
            off = model.add_var(var_type=BINARY)
            on = model.add_var(var_type=BINARY)
            model += off + on == 1
            if forced[ev_index] is not None:
                model += on == forced[ev_index]
            off_vars.append(off)
            on_vars.append(on)
        stage_on.append([off_vars, on_vars])
    count = add_charger_group_limits(
        model=model,
        groups=groups,
        chargers=chargers,
        ev_charger_ids=assignments,
        ampere_factors=phase_counts,
        ev_charge_stages=stages,
        stage_on=stage_on,
        intervals=intervals,
    )
    return model.optimize(), count


class ChargerModelTests(unittest.TestCase):
    def test_explicit_phase_mapping_is_permutation(self):
        c = physical_charger('c', mapping=['L2', 'L3', 'L1'])
        self.assertEqual(c.phase_mapping[0], 'L2')

    def test_default_single_phase_terminal_after_rotation(self):
        c = ChargerConfig(id="c", max_current=16, phase_mapping=["L2", "L3", "L1"])
        self.assertEqual(c.grid_phases(1), ("L2",))
        self.assertEqual(c.grid_phases(3), ("L2", "L3", "L1"))
        self.assertEqual(c.model_dump(mode="json")["phase_mapping"], ["L2", "L3", "L1"])

    def test_single_phase_terminal_override_after_rotation(self):
        c = physical_charger("c", mapping=["L2", "L3", "L1"], phase="L2")
        self.assertEqual(c.grid_phases(1), ("L3",))

    def test_invalid_phase_mapping_length_and_names(self):
        for mapping in (["L1", "L2", "L3", "L1"], ["L1", "L2", "L4"]):
            with self.subTest(mapping=mapping), self.assertRaises(ValueError):
                physical_charger("c", mapping=mapping)

    def test_duplicate_phase_mapping_is_rejected(self):
        with self.assertRaises(ValueError):
            physical_charger('c', mapping=['L2', 'L2', 'L1'])

    def test_missing_phase_mapping_is_rejected(self):
        with self.assertRaises(ValueError):
            physical_charger('c', mapping=['L1', 'L2'])

    def test_single_phase_terminal_is_validated(self):
        with self.assertRaises(ValueError):
            physical_charger('c', phase='L4')

    def test_invalid_group_limit_is_rejected(self):
        with self.assertRaises(ValueError):
            charging_group(limit=(25, 0, 25))

    def test_configuration_fields_exist(self):
        self.assertIn('chargers', ConfigurationV2.model_fields)
        self.assertIn('charger_groups', ConfigurationV2.model_fields)
        self.assertIn('charger', EVConfig.model_fields)
        self.assertEqual(ConfigurationV2.model_fields['chargers'].default_factory(), [])

    def test_unknown_group_reference_rejected(self):
        config = ConfigurationV0.model_construct(
            chargers=[physical_charger('c', group='missing')],
            charger_groups=[], electric_vehicle=[],
        )
        with self.assertRaisesRegex(ValueError, 'unknown charger group'):
            ConfigurationV0.validate_charger_and_group_references(config)

    def test_unknown_ev_charger_rejected(self):
        config = ConfigurationV0.model_construct(
            chargers=[], charger_groups=[],
            electric_vehicle=[SimpleNamespace(charger='missing')],
        )
        with self.assertRaisesRegex(ValueError, 'unknown charger'):
            ConfigurationV0.validate_charger_and_group_references(config)

    def test_duplicate_charger_rejected(self):
        config = ConfigurationV0.model_construct(
            chargers=[physical_charger('same'), physical_charger('same')],
            charger_groups=[charging_group()], electric_vehicle=[],
        )
        with self.assertRaisesRegex(ValueError, 'Duplicate charger'):
            ConfigurationV0.validate_charger_and_group_references(config)

    def test_same_charger_two_evs_rejected(self):
        config = ConfigurationV0.model_construct(
            chargers=[physical_charger('same')], charger_groups=[charging_group()],
            electric_vehicle=[SimpleNamespace(charger='same'), SimpleNamespace(charger='same')],
        )
        with self.assertRaisesRegex(ValueError, 'multiple EVs'):
            ConfigurationV0.validate_charger_and_group_references(config)


class ChargerMIPTests(unittest.TestCase):
    def test_legacy_config_without_chargers_unmodified(self):
        status, count = stage_model(groups=[], chargers=[], assignments=[None, None])
        self.assertEqual(status, OptimizationStatus.OPTIMAL)
        self.assertEqual(count, 0)

    def test_two_16_a_on_shared_phase_rejected(self):
        status, count = stage_model()
        self.assertEqual(status, OptimizationStatus.INFEASIBLE)
        self.assertGreater(count, 0)

    def test_16_plus_6_a_accepted(self):
        status, _ = stage_model(amps=(16, 6))
        self.assertEqual(status, OptimizationStatus.OPTIMAL)

    def test_optional_second_ev_can_be_off(self):
        status, _ = stage_model(forced=(1, None))
        self.assertEqual(status, OptimizationStatus.OPTIMAL)

    def test_rotated_single_phase_on_different_grid_phases(self):
        rotated = physical_charger('renault', mapping=['L2', 'L3', 'L1'])
        status, _ = stage_model(
            chargers=[rotated, physical_charger('passat')],
            phase_counts=(1, 1),
        )
        self.assertEqual(status, OptimizationStatus.OPTIMAL)

    def test_rotated_three_phase_still_loads_all_phases(self):
        rotated = physical_charger('renault', mapping=['L2', 'L3', 'L1'])
        status, _ = stage_model(chargers=[rotated, physical_charger('passat')])
        self.assertEqual(status, OptimizationStatus.INFEASIBLE)

    def test_single_phase_terminal_l2_is_honored(self):
        status, _ = stage_model(
            chargers=[physical_charger('renault', phase='L2'), physical_charger('passat')],
            phase_counts=(1, 1),
        )
        self.assertEqual(status, OptimizationStatus.OPTIMAL)

    def test_two_independent_groups_do_not_cross_limit(self):
        status, _ = stage_model(
            groups=[charging_group('group1'), charging_group('group2')],
            chargers=[physical_charger('renault', group='group1'),
                      physical_charger('passat', group='group2')],
        )
        self.assertEqual(status, OptimizationStatus.OPTIMAL)

    def test_unequal_per_phase_group_limit(self):
        status, _ = stage_model(groups=[charging_group(limit=(32, 15, 25))])
        self.assertEqual(status, OptimizationStatus.INFEASIBLE)

    def test_physical_charger_current_limit_is_enforced(self):
        status, _ = stage_model(
            chargers=[physical_charger('renault', max_amp=10),
                      physical_charger('passat')],
            forced=(1, 0),
        )
        self.assertEqual(status, OptimizationStatus.INFEASIBLE)

    def test_invalid_unknown_charger_fails_closed(self):
        with self.assertRaisesRegex(ValueError, 'Unknown charger'):
            stage_model(assignments=['missing', 'passat'])

    def test_multiple_intervals_constraints(self):
        status, count = stage_model(intervals=3, forced=(1, 0))
        self.assertEqual(status, OptimizationStatus.OPTIMAL)
        self.assertEqual(count, 3 * 5)  # 2 charger caps + 3 nonempty phase caps


if __name__ == '__main__':
    unittest.main(verbosity=2)
