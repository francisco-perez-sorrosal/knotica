"""Which part of the canary's build turns each outer-loop test green.

The canary holdout is built in four parts on one branch, each planned and verified on its own.
Until a part is built, its outer-loop tests fail for the reason that part removes. This module
lists the tests of the parts not built yet; ``conftest.py`` marks them as expected failures and
does not run them, so the suite says whether what is built so far holds.

A part's entry is deleted in the commit that starts that part, and from then on its tests run
and are red until its steps turn them green. The module and the hook are deleted before the
step lands. A test that passes today on purpose (a guard) is never listed.
"""

from __future__ import annotations

#: The tests of each part not built yet, by what that part builds. Ids are relative to this folder.
NOT_YET_BUILT: dict[str, frozenset[str]] = {
    "the canary's band, alarm and reports": frozenset(
        {
            "test_canary_adoption_refusals.py::test_each_refused_adoption_of_the_canary_band_exits_with_its_status_and_writes_nothing[_measurements_at_two_commits-1]",
            "test_canary_adoption_refusals.py::test_each_refused_adoption_of_the_canary_band_exits_with_its_status_and_writes_nothing[_measurements_on_two_instruments-1]",
            "test_canary_adoption_refusals.py::test_each_refused_adoption_of_the_canary_band_exits_with_its_status_and_writes_nothing[_fewer_than_five_kept_repeats-1]",
            "test_canary_adoption_refusals.py::test_each_refused_adoption_of_the_canary_band_exits_with_its_status_and_writes_nothing[_a_pooled_spread_of_zero-1]",
            "test_canary_adoption_refusals.py::test_each_refused_adoption_of_the_canary_band_exits_with_its_status_and_writes_nothing[_a_multiple_above_ten-1]",
            "test_canary_adoption_refusals.py::test_each_refused_adoption_of_the_canary_band_exits_with_its_status_and_writes_nothing[_measurements_on_a_set_no_longer_in_force-1]",
            "test_canary_adoption_refusals.py::test_each_refused_adoption_of_the_canary_band_exits_with_its_status_and_writes_nothing[_keep_with_a_baseline_on_another_set-1]",
            "test_canary_adoption_refusals.py::test_each_refused_adoption_of_the_canary_band_exits_with_its_status_and_writes_nothing[_none_with_a_measurement_id-2]",
            "test_canary_adoption_refusals.py::test_each_refused_adoption_of_the_canary_band_exits_with_its_status_and_writes_nothing[_none_with_mean-2]",
            "test_canary_adoption_refusals.py::test_each_refused_adoption_of_the_canary_band_exits_with_its_status_and_writes_nothing[_none_with_a_multiple-2]",
            "test_canary_adoption_refusals.py::test_each_refused_adoption_of_the_canary_band_exits_with_its_status_and_writes_nothing[_none_with_no_band_in_use-1]",
            "test_canary_adoption_refusals.py::test_each_refused_adoption_of_the_canary_band_exits_with_its_status_and_writes_nothing[_declared_agent-6]",
            "test_canary_adoption_refusals.py::test_each_refused_adoption_of_the_canary_band_exits_with_its_status_and_writes_nothing[_declared_gate-6]",
            "test_canary_adoption_refusals.py::test_each_refused_adoption_of_the_canary_band_exits_with_its_status_and_writes_nothing[_declared_policy-6]",
            "test_canary_alarm_main_side.py::test_a_fired_look_records_both_sides_and_the_commit_both_baselines_were_taken_at",
            "test_canary_alarm_main_side.py::test_the_main_side_takes_its_three_numbers_from_the_stored_records",
            "test_canary_alarm_main_side.py::test_a_look_whose_main_answers_fell_beyond_the_main_band_is_quiet_and_says_fell",
            "test_canary_alarm_main_side.py::test_a_look_that_falls_while_the_main_answers_rose_fires_and_says_rose",
            "test_canary_alarm_main_side.py::test_a_main_scalar_lowered_by_token_cost_alone_leaves_the_main_side_held_and_the_alarm_fires",
            "test_canary_alarm_main_side.py::test_a_mean_main_baseline_is_compared_as_the_mean_quality_of_its_kept_repeats",
            "test_canary_alarm_main_side.py::test_a_look_on_another_instrument_than_the_canary_baseline_is_unarmed_reading_mismatch",
            "test_canary_alarm_main_side.py::test_a_look_on_a_topic_whose_stored_main_baseline_is_gone_is_unarmed_main_no_baseline",
            "test_canary_alarm_main_side.py::test_a_look_paired_with_a_main_reading_on_another_golden_set_is_unarmed_main_baseline_mismatch",
            "test_canary_alarm_main_side.py::test_a_look_whose_mean_main_baseline_has_lost_a_measurement_record_is_unarmed",
            "test_canary_band_and_alarm.py::test_adopting_canary_measurements_with_mean_sets_the_canary_band_and_baseline_and_nothing_main",
            "test_canary_band_and_alarm.py::test_adopting_a_main_measurement_as_the_canarys_is_refused_writing_nothing",
            "test_canary_band_and_alarm.py::test_keep_is_refused_while_the_canary_has_no_baseline",
            "test_canary_band_and_alarm.py::test_canary_on_improve_loop_without_adopt_band_exits_2",
            "test_canary_band_and_alarm.py::test_a_look_that_falls_beyond_the_canarys_noise_while_the_main_sets_answers_held_fires",
            "test_canary_band_and_alarm.py::test_a_decided_look_records_how_many_standard_errors_each_side_moved",
            "test_canary_band_and_alarm.py::test_a_look_on_the_canarys_baseline_is_quiet",
            "test_canary_band_and_alarm.py::test_the_detectable_loss_follows_the_alarm_multiple_the_spread_and_the_baseline_runs",
            "test_canary_band_and_alarm.py::test_a_scored_look_also_records_the_conservative_loss_in_scalar_and_in_questions",
            "test_canary_band_and_alarm.py::test_a_look_where_no_main_reading_was_taken_is_unarmed_and_unpaired",
            "test_canary_band_and_alarm.py::test_with_the_main_band_out_of_use_a_look_is_unarmed_main_no_band",
            "test_canary_band_and_alarm.py::test_a_firing_stands_after_a_quiet_look_paired_with_the_same_generation",
            "test_canary_band_and_alarm.py::test_a_firing_gives_way_to_a_quiet_look_paired_with_a_higher_main_generation",
            "test_canary_band_and_alarm.py::test_a_firing_stands_after_an_unpaired_look",
            "test_canary_band_and_alarm.py::test_a_new_adoption_of_the_canary_band_ends_a_firing",
            "test_canary_band_and_alarm.py::test_a_quiet_alarm_followed_by_an_unarmed_look_reads_unarmed_with_that_looks_reason",
            "test_canary_band_and_alarm.py::test_a_fired_alarm_reaches_the_attention_view_saying_the_main_answers_held_and_lists_each_look",
            "test_canary_band_and_alarm.py::test_a_quiet_alarm_puts_nothing_in_the_attention_view",
            "test_canary_band_and_alarm.py::test_the_table_of_a_canary_evaluation_prints_the_scalar_with_its_band_to_four_decimals",
            "test_canary_baseline_commit.py::test_putting_the_canary_band_into_use_at_another_commit_is_not_refused_and_says_so",
            "test_canary_baseline_commit.py::test_after_the_main_baseline_moves_to_another_commit_a_look_is_unarmed",
            "test_canary_baseline_commit.py::test_a_move_of_the_main_baseline_reads_unarmed_before_any_further_look[after-a-quiet-look]",
            "test_canary_baseline_commit.py::test_a_move_of_the_main_baseline_reads_unarmed_before_any_further_look[after-an-unarmed-look]",
            "test_canary_baseline_commit.py::test_a_firing_stands_through_a_move_of_the_main_baseline_and_its_record_is_unchanged",
            "test_canary_baseline_commit.py::test_taking_the_main_band_out_of_use_reads_unarmed_before_any_further_look",
            "test_canary_baseline_commit.py::test_a_firing_stands_when_the_main_band_is_taken_out_of_use",
            "test_canary_baseline_commit.py::test_a_fired_alarm_rests_on_the_reading_that_fired",
            "test_canary_baseline_commit.py::test_a_quiet_alarm_rests_on_the_readings_paired_with_the_highest_generation",
            "test_canary_baseline_commit.py::test_a_repeat_measurement_never_clears_a_firing",
            "test_canary_loss_and_reports.py::test_when_the_independence_check_failed_the_conservative_loss_uses_the_chi_square_bound",
            "test_canary_loss_and_reports.py::test_the_same_measurements_give_the_same_conservative_loss_on_every_adoption",
            "test_canary_loss_and_reports.py::test_a_canary_evaluation_prints_the_conservative_loss_and_never_the_central_one",
            "test_canary_loss_and_reports.py::test_metrics_read_lists_each_reading_with_its_conservative_loss_and_never_the_central_one",
            "test_canary_loss_and_reports.py::test_neither_the_summary_nor_the_attention_view_shows_the_central_loss",
            "test_canary_loss_and_reports.py::test_the_canary_table_says_the_adopted_band_is_stale_after_a_new_freeze",
            "test_canary_loss_and_reports.py::test_the_table_of_an_ordinary_evaluation_adds_a_line_with_the_canary_scalar_and_its_band",
            "test_canary_loss_and_reports.py::test_the_summary_of_one_topic_lists_the_canarys_recorded_measurements",
            "test_canary_loss_and_reports.py::test_the_nudge_counts_a_fired_alarm_among_topics_whose_main_answers_held",
            "test_canary_states.py::test_a_new_freeze_leaves_the_band_stale_on_another_set_and_ends_a_firing",
            "test_canary_states.py::test_with_no_readable_manifest_the_band_reads_stale_on_another_set_and_looks_are_null",
            "test_canary_states.py::test_taking_the_canary_band_out_of_use_ends_a_firing",
            "test_canary_states.py::test_an_unloadable_canary_reads_unloadable_with_the_first_reason_in_every_report[manifest_missing]",
            "test_canary_states.py::test_an_unloadable_canary_reads_unloadable_with_the_first_reason_in_every_report[manifest_unreadable]",
            "test_canary_states.py::test_an_unloadable_canary_reads_unloadable_with_the_first_reason_in_every_report[manifest_of_another_split]",
            "test_canary_states.py::test_an_unloadable_canary_reads_unloadable_with_the_first_reason_in_every_report[manifest_without_its_digests]",
            "test_canary_states.py::test_an_unloadable_canary_reads_unloadable_with_the_first_reason_in_every_report[file_missing]",
            "test_canary_states.py::test_an_unloadable_canary_reads_unloadable_with_the_first_reason_in_every_report[file_edited]",
            "test_canary_states.py::test_an_unloadable_canary_reads_unloadable_with_the_first_reason_in_every_report[two_questions_equal]",
            "test_canary_states.py::test_an_unloadable_canary_reads_unloadable_with_the_first_reason_in_every_report[equal_to_a_golden_question]",
            "test_canary_states.py::test_an_unloadable_canary_reads_unloadable_with_the_first_reason_in_every_report[equal_to_a_trainset_row]",
            "test_canary_states.py::test_an_unloadable_canary_reads_unloadable_with_the_first_reason_in_every_report[another_split_and_an_edited_file]",
            "test_canary_states.py::test_digests_edited_by_hand_with_the_seal_kept_read_frozen_and_are_refused_at_the_next_act",
            "test_canary_states.py::test_a_canary_folder_holding_neither_frozen_file_reads_none_whatever_readings_remain",
            "test_canary_surfaces.py::test_with_no_canary_every_report_reads_state_none_and_the_attention_view_carries_no_alarm",
            "test_canary_surfaces.py::test_with_no_canary_the_json_of_improve_eval_carries_a_canary_key_reading_none",
        }
    ),
}
