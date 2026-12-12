# Baseline: test and CI coverage

## Identity and scope

The tested commit is `302fd9c9139b2be59ad565326fd9a3a09f8e6147` on the plan branch. All test commands ran from the worktree root on Linux 6.6.87.2 WSL2 x86_64 and Python 3.14.4. The input was the committed synthetic `sample-data/` and isolated temporary files. The autouse settings fixture isolates each test from user settings. Raw logs are outside Git. No app command used real data or services.

The existing environment has the versions in `uv.lock`: duckdb 2.0.1, fpdf2 2.9.0, pdfplumber 0.11.11, platformdirs 4.14.9, sv-ttk 2.6.1, PyYAML 6.0.4, pytest 9.2.0 and ruff 0.17.6. Installed lock packages had no version mismatch; platform-specific uninstalled packages were not required. Controls are pinned by `scripts/controls-requirements.txt` to commit `651543baf8d308ec4e0ca0e69fb12a52fb0d6848`.

## Local gates and timing

Use the project environment Python, with `PYTHONPATH=$PWD/src`, `PYTHONDONTWRITEBYTECODE=1` and an external temporary directory. Full product gate: `python -m pytest -p no:cacheprovider --basetemp=<external-new-directory> -v -ra --durations=30`. Three consecutive runs, same environment and inputs, took 17.88, 18.09 and 17.53 seconds wall time. Median 17.88, range 0.56 seconds. Each had 672 passed, one skipped and 80 passed subtests. First run includes process startup and imports, but is not an installation or cold OS-cache measurement. No cold dependency installation was measured. The skip is `OldCopyTest` / `test_old_copy_matches_after_adopt_apply`: history of the plan is not available. It appears in each run. Pytest collection reported 673 nodes.

The plan step 04 command `python -m unittest discover -s tests -v` also passed: 43 tests, one skipped for the same reason, in 6.671 seconds. It mainly discovers unittest control tests and does not substitute for full pytest. `python -m ruff check .`, `python3 scripts/plan_preflight.py --all`, and `python3 scripts/check_context.py` passed. The latter ran index, plan, local-link, secrets, personal-data and forbidden-artifact checks through the pinned controls. The tracked-files guard is also a hosted check. The PR range guard is applicable only to pull requests. It was not run against an invented range.

## Hosted contract

Authenticated read-only branch and rules queries returned `main` unprotected, no required status contexts or checks, and an empty ruleset list. Thus there is no hosted required check in that response. The workflow has the `context` job on pull requests, pushes to main, and manual dispatch. It has read-only contents permission and no matrix or product test job. It runs tracked secret guard, PR-only range guard, all-plan preflight, pinned control installation, the ci control profile, and always uploads `controls-report`. No release or deployment job is defined in this workflow.

Main run 49005752823, attempt 1, checked the baseline SHA and completed `context` successfully. Queue was about 47 seconds, checkout 1 second, control install 5 seconds, control run 1 second, and artifact upload 1 second. The PR-only range guard was skipped on the push. The artifact existed, size 507 bytes. No hosted product test, deploy, or publish stage occurred; there is no duration for those stages. Hosted timings are not comparable to local product timings.

## Setup profile and proposed scope

A separate instrumented full run also passed with the same outcomes. Inclusive wrapper timings, which overlap and are not additive: 546 YAML safe loads in 0.565 seconds; at least 430 intercepted product `load_config` calls in 0.541 seconds; 134 `db.connect` calls in 2.357 seconds; 984 recursive `copytree` calls in 0.386 seconds; 199 subprocess starts in 0.089 seconds, excluding child runtime. Imports bound before wrapping can bypass the product wrapper. Copy counts include recursive calls. No hash count was captured; the control tests exercise SHA-256 fingerprints. PDF and subprocess work remains visible in the slow test timings, not isolated totals. The first full run's largest calls were template smoke 1.21 seconds, forbidden-name guard 0.96, each-rule guard 0.71, and large-file guard 0.60. PDF many-page calls were 0.20–0.24 seconds. Instrumentation changes timing, so use the uninstrumented runs for comparisons.

`tests/test_config.py` creates its `raw` fixture 40 times. Each reads and parses the same sample YAML and deep-copies it before a test mutates it. A 1,000-iteration scratch microbenchmark took 1.148 seconds for read, parse and copy versus 0.007 seconds for copying one parsed seed. This suggests about 0.046 seconds per suite before fixture overhead, not a guaranteed full-gate gain. Step 02 can test a private per-session seed with per-test deep copies, while keeping generated input serialization and every `load_config` validation call. Prove separate mutable copies and changed-input behavior. The seed must represent the committed sample snapshot; do not cache mutable application configuration or invalid-input parser tests. Measure the full gate before claiming a gain.

`db.connect` creates an in-memory database, creates a missing current-year CSV, and builds views with a per-root search path and current file list. Those operations are tested and observe file mutations. Reusing a seeded database without rebinding views and preserving setup behavior risks changing these boundaries. No safe equivalent seed was demonstrated. The data-root copy also provides per-test mutable isolation. Keep both until a measured experiment proves equivalence. Product config callers include CLI, GUI logic, importer, doctor and time entries; their inputs may differ or change. Rates and periods flow through CSV views into business logic, with client choice and effective dates covered by dedicated tests. Keep these boundaries and all amount, rounding, transaction, numbering, migration, backup, PDF, launcher, CLI and DAO tests.

No assertion group is established as equivalent at the same layer, input and observable effect. Similar sample-value checks and CLI or GUI checks serve different boundaries. Retire none without an explicit old-to-retained assertion and gate map plus a negative check. No product, workflow or public interface change is proposed by this baseline.

## Inventory

The following groups reconstruct exact pytest node IDs. Join each group heading and each listed item with the pytest node separator (two colons). A heading with a slash has a file and class; replace the slash with the same separator. Parameter suffixes are literal. All nodes passed except the history-dependent skip above. The 80 unittest subtests are within their parent nodes: the exact loops, input values and assertions are in `tests/test_plan_preflight.py` and `tests/test_secret_guard.py` at this commit. These include graph overlap, argument and relation cases, rule samples, generic formats, placeholders and forbidden names. No separate subtest IDs are collected by pytest.

### `tests/test_backup.py`

- `test_zip_holds_config_and_every_csv`
- `test_zip_does_not_hold_the_backups_folder`
- `test_25_backups_leave_the_newest_20`
- `test_prune_keeps_other_files`
- `test_newest_age`
- `test_no_invoicing_folder_is_an_error`
- `test_cli_handler`
- `test_cli_handler_without_data_root`
- `test_inv_backup_command_makes_a_zip`

### `tests/test_cli.py`

- `test_help_exits_zero`
- `test_subcommand_help_exists[init]`
- `test_subcommand_help_exists[add]`
- `test_subcommand_help_exists[list]`
- `test_subcommand_help_exists[edit]`
- `test_subcommand_help_exists[rm]`
- `test_subcommand_help_exists[invoice]`
- `test_subcommand_help_exists[invoices]`
- `test_subcommand_help_exists[sent]`
- `test_subcommand_help_exists[paid]`
- `test_subcommand_help_exists[void]`
- `test_subcommand_help_exists[sql]`
- `test_subcommand_help_exists[shell]`
- `test_subcommand_help_exists[import]`
- `test_subcommand_help_exists[doctor]`
- `test_subcommand_help_exists[backup]`
- `test_subcommand_help_exists[gui]`
- `test_import_kinds`
- `test_sql_list_and_invoice_modes`
- `test_no_command_prints_help`
- `test_parse_date[2026-01-05-expected0]`
- `test_parse_date[1/5-expected1]`
- `test_parse_date[12/31/2025-expected2]`
- `test_parse_date[today-expected3]`
- `test_parse_date[yesterday-expected4]`
- `test_parse_date[-0-expected5]`
- `test_parse_date[-3-expected6]`
- `test_parse_date[-30-expected7]`
- `test_parse_date_bad[]`
- `test_parse_date_bad[abc]`
- `test_parse_date_bad[2026-13-01]`
- `test_parse_date_bad[2/30]`
- `test_parse_date_bad[13/1]`
- `test_parse_date_bad[1/2/26]`
- `test_parse_date_bad[tomorrow]`
- `test_parse_hours[2.5-expected0]`
- `test_parse_hours[3-expected1]`
- `test_parse_hours[2:30-expected2]`
- `test_parse_hours[2h30-expected3]`
- `test_parse_hours[0:15-expected4]`
- `test_parse_hours[1h0-expected5]`
- `test_parse_hours_bad[]`
- `test_parse_hours_bad[abc]`
- `test_parse_hours_bad[2:60]`
- `test_parse_hours_bad[2h75]`
- `test_parse_hours_bad[-1]`
- `test_parse_hours_bad[1.2.3]`
- `test_parse_hours_bad[2:]`
- `test_add_date_forms[2026-01-05-2026-01-05]`
- `test_add_date_forms[1/5-2026-01-05]`
- `test_add_date_forms[12/31/2025-2025-12-31]`
- `test_add_date_forms[today-2026-03-15]`
- `test_add_date_forms[yesterday-2026-03-14]`
- `test_add_date_forms[-3-2026-03-12]`
- `test_add_without_date_uses_today`
- `test_add_hours_forms[2.5-2.5]`
- `test_add_hours_forms[2:30-2.5]`
- `test_add_hours_forms[2h30-2.5]`
- `test_add_hours_forms[3-3.0]`
- `test_add_hours_forms[0:15-0.25]`
- `test_add_category_option_and_free_text_give_the_same_description`
- `test_add_to_a_client_that_is_not_active`
- `test_add_bad_input_is_a_one_line_error[argv0-nobody]`
- `test_add_bad_input_is_a_one_line_error[argv1-lunch]`
- `test_add_bad_input_is_a_one_line_error[argv2-abc]`
- `test_add_bad_input_is_a_one_line_error[argv3-2026-13-01]`
- `test_add_bad_input_is_a_one_line_error[argv4-zero]`
- `test_add_without_data_root_is_an_error`
- `test_list_shows_unbilled_rows_only_by_default`
- `test_list_all_shows_billed_rows`
- `test_list_client_and_dates`
- `test_edit_changes_an_entry`
- `test_edit_moves_an_entry_to_another_year`
- `test_edit_refuses_a_billed_entry`
- `test_edit_with_no_change_and_unknown_id`
- `test_rm_with_yes_removes_the_entry`
- `test_rm_asks_for_confirmation[y-True]`
- `test_rm_asks_for_confirmation[YES-True]`
- `test_rm_asks_for_confirmation[n-False]`
- `test_rm_asks_for_confirmation[-False]`
- `test_rm_refuses_a_billed_entry`
- `test_write_commands_need_force_when_another_host_has_the_lock[argv0]`
- `test_write_commands_need_force_when_another_host_has_the_lock[argv1]`
- `test_write_commands_need_force_when_another_host_has_the_lock[argv2]`
- `test_list_continues_with_a_warning_when_another_host_has_the_lock`
- `test_an_old_lock_does_not_stop_a_write`
- `test_invoice_without_a_flag_prints_the_draft_summary`
- `test_invoice_options_set_the_period_the_date_and_the_number`
- `test_invoice_finalize_then_list_sent_paid_and_void`
- `test_invoice_preview_changes_no_data`
- `test_client_option_removes_the_doubt_when_two_clients_share_a_number`
- `test_invoice_commands_bad_input_is_a_one_line_error[argv0-nobody]`
- `test_invoice_commands_bad_input_is_a_one_line_error[argv1-no unbilled]`
- `test_invoice_commands_bad_input_is_a_one_line_error[argv2-already exists]`
- `test_invoice_commands_bad_input_is_a_one_line_error[argv3-abc]`
- `test_invoice_commands_bad_input_is_a_one_line_error[argv4-13/45]`
- `test_invoice_commands_bad_input_is_a_one_line_error[argv5-is after]`
- `test_invoice_commands_bad_input_is_a_one_line_error[argv6-nobody]`
- `test_invoice_commands_bad_input_is_a_one_line_error[argv7-number 9]`
- `test_invoice_commands_bad_input_is_a_one_line_error[argv8-zzzzzzzz]`
- `test_invoice_commands_bad_input_is_a_one_line_error[argv9-acme]`
- `test_invoice_writes_need_force_when_another_host_has_the_lock[argv0]`
- `test_invoice_writes_need_force_when_another_host_has_the_lock[argv1]`
- `test_invoice_writes_need_force_when_another_host_has_the_lock[argv2]`
- `test_invoice_writes_need_force_when_another_host_has_the_lock[argv3]`
- `test_invoice_reads_continue_with_a_warning_when_another_host_has_the_lock`

### `tests/test_config.py`

- `test_sample_loads_three_clients_in_file_order`
- `test_sample_values`
- `test_load_accepts_str_path`
- `test_defaults_for_optional_keys`
- `test_all_placeholders_are_allowed`
- `test_missing_file`
- `test_bad_yaml`
- `test_top_level_must_be_a_mapping[]`
- `test_top_level_must_be_a_mapping[- a\n- b\n]`
- `test_top_level_must_be_a_mapping[just text\n]`
- `test_unknown_top_key`
- `test_unknown_me_key`
- `test_unknown_category_key`
- `test_unknown_client_key`
- `test_unknown_bill_to_key`
- `test_missing_top_key[me]`
- `test_missing_top_key[categories]`
- `test_missing_top_key[clients]`
- `test_missing_client_key[name]`
- `test_missing_client_key[cadence]`
- `test_missing_client_key[layout]`
- `test_missing_client_key[pdf_folder]`
- `test_missing_client_key[file_label]`
- `test_missing_client_key[for_line]`
- `test_missing_me_name`
- `test_bad_cadence`
- `test_bad_layout`
- `test_active_must_be_bool`
- `test_bad_number_start[0]`
- `test_bad_number_start[-1]`
- `test_bad_number_start[1]`
- `test_bad_number_start[1.5]`
- `test_bad_number_start[True]`
- `test_address_lines_must_be_a_list`
- `test_clients_must_not_be_empty`
- `test_categories_must_not_be_empty`
- `test_agency_needs_bill_to`
- `test_direct_becomes_agency_without_bill_to`
- `test_bill_to_needs_name`
- `test_duplicate_category_name`
- `test_alias_collision_between_two_categories`
- `test_alias_equal_to_a_category_name`
- `test_alias_twice_in_one_category`
- `test_for_line_unknown_placeholder[{month}]`
- `test_for_line_unknown_placeholder[{}]`
- `test_for_line_unknown_placeholder[{0}]`
- `test_for_line_unknown_placeholder[{period_month.year}]`
- `test_for_line_unbalanced_brace`
- `test_new_id_length_and_alphabet`
- `test_model_classes_are_frozen`
- `test_invoice_defaults_and_optional_fields`
- `test_no_float_in_a_money_field`
- `test_no_money_field_is_declared_as_float`

### `tests/test_db.py`

- `test_views_read_the_csv_files`
- `test_views_have_explicit_types`
- `test_description_with_a_comma_is_one_column`
- `test_conflict_copy_is_not_read`
- `test_all_real_year_files_are_read`
- `test_year_files_with_different_line_endings[True]`
- `test_year_files_with_different_line_endings[False]`
- `test_connect_creates_the_file_of_the_current_year`
- `test_connect_works_with_only_an_empty_year_file`
- `test_connect_without_the_invoicing_folder_is_an_error`
- `test_no_duckdb_file_is_created`
- `test_saved_queries_are_found_from_any_directory`
- `test_each_saved_query_runs[billed_by_month]`
- `test_each_saved_query_runs[hours_by_client_year]`
- `test_each_saved_query_runs[unbilled]`
- `test_each_saved_query_runs[unpaid]`
- `test_unbilled_query_gives_only_entries_without_invoice`
- `test_unpaid_query`
- `test_hours_by_client_year_query`
- `test_billed_by_month_query`
- `test_unknown_query_name_is_an_error`
- `test_inv_sql_prints_a_table`
- `test_inv_sql_list`
- `test_inv_sql_unknown_name_is_a_one_line_error`
- `test_inv_sql_without_a_name_is_a_one_line_error`
- `test_inv_sql_without_a_data_root_is_a_one_line_error`
- `test_shell_runs_a_statement_and_stops_at_quit`
- `test_shell_reads_a_statement_of_many_lines`
- `test_shell_continues_after_an_sql_error`
- `test_shell_reads_the_keyboard_with_the_prompt`
- `test_inv_shell_ends_at_the_end_of_the_input`
- `test_inv_shell_without_a_data_root_is_a_one_line_error`

### `tests/test_describe.py`

- `test_singular_label_becomes_plural_and_newline_becomes_space`
- `test_wrapped_sample_round_trips`
- `test_compose_example_from_spec`
- `test_repeated_label_joins_with_semicolon`
- `test_output_is_in_config_order`
- `test_leftover_before_first_label_is_kept_first`
- `test_text_without_label_is_all_leftover`
- `test_no_categories_gives_leftover`
- `test_trailing_marks_are_not_doubled[Meetings: standup.-Meetings: standup.]`
- `test_trailing_marks_are_not_doubled[Meetings: standup-Meetings: standup.]`
- `test_trailing_marks_are_not_doubled[Meetings: standup..-Meetings: standup.]`
- `test_trailing_marks_are_not_doubled[Meetings: why now?-Meetings: why now?]`
- `test_trailing_marks_are_not_doubled[Meetings: done!-Meetings: done!]`
- `test_trailing_marks_are_not_doubled[Meetings: why now? Analysis: done!-Meetings: why now? Analyses: done!]`
- `test_compose_does_not_double_a_dot_in_a_section`
- `test_original_casing_is_kept`
- `test_labels_are_case_insensitive_and_allow_spaces_before_colon`
- `test_label_must_be_a_whole_word`
- `test_text_in_parentheses_is_kept`
- `test_empty_segment_is_dropped`
- `test_compose_skips_empty_sections_and_accepts_aliases`
- `test_compose_rejects_an_unknown_category`
- `test_merge_two_entries_of_one_day`
- `test_merge_keeps_leftover_text_first`
- `test_merge_of_one_entry_is_parse_then_compose`
- `test_parse_then_compose_is_stable[Meetings: Sample review. Analysis: Testing sample functions from\nthe example system.]`
- `test_parse_then_compose_is_stable[Meetings: Data strategy. Analyses: ADO 1001,\nSAMPLE_COLUMN.]`
- `test_parse_then_compose_is_stable[Intro text. Meeting: a. Meeting: b? Analysis: c...]`
- `test_parse_then_compose_is_stable[Meetings: standup; planning. Discussion: scope!]`
- `test_parse_then_compose_is_stable[No label here]`
- `test_works_with_the_config_model_category`

### `tests/test_doctor.py`

- `test_clean_data_has_no_findings`
- `test_findings_are_one_line`
- `test_config_missing`
- `test_config_not_valid`
- `test_data_root_not_found`
- `test_lock_held_elsewhere`
- `test_lock_that_does_not_count`
- `test_conflict_copies`
- `test_time_entries_without_a_rate`
- `test_time_entries_with_an_unknown_client`
- `test_billed_entries_with_an_unknown_invoice`
- `test_invoices_with_a_missing_pdf`
- `test_duplicate_numbers`
- `test_pay_periods_end_in_less_than_30_days`
- `test_header_mismatch`
- `test_quick_checks_are_a_subset`
- `test_merge_onedrive_copy_with_a_new_row_and_a_differing_row`
- `test_merge_invoices_copy_by_invoice_id`
- `test_merge_does_not_add_an_entry_that_is_in_a_different_year_file`
- `test_merge_keeps_a_copy_that_it_cannot_merge`
- `test_merge_does_not_overwrite_an_old_merged_copy`
- `test_cli_doctor_clean_data_exits_zero`
- `test_cli_doctor_warnings_only_exits_zero`
- `test_cli_doctor_error_exits_one`
- `test_cli_doctor_without_data_root_exits_one`
- `test_cli_doctor_data_root_that_is_absent`
- `test_cli_doctor_merge_conflicts`
- `test_cli_doctor_does_not_merge_when_another_host_has_the_lock`

### `tests/test_guilogic.py`

- `test_active_clients_are_in_config_order`
- `test_start_client_is_the_last_one_if_active[beta-beta]`
- `test_start_client_is_the_last_one_if_active[None-acme]`
- `test_start_client_is_the_last_one_if_active[gamma-acme]`
- `test_start_client_is_the_last_one_if_active[unknown-acme]`
- `test_start_client_needs_an_active_client`
- `test_step_date[2026-11-25-1-2026-11-26]`
- `test_step_date[2026-11-25--1-2026-11-24]`
- `test_step_date[2026-12-31-1-2027-01-01]`
- `test_step_date[2026-03-01--1-2026-02-28]`
- `test_step_date[11/3-1-2026-11-04]`
- `test_step_date[today--1-2026-11-24]`
- `test_step_date[yesterday-1-2026-11-25]`
- `test_step_date[-3--1-2026-11-21]`
- `test_step_date_is_none_without_a_full_date[]`
- `test_step_date_is_none_without_a_full_date[2026]`
- `test_step_date_is_none_without_a_full_date[2026-11]`
- `test_step_date_is_none_without_a_full_date[-]`
- `test_step_date_is_none_without_a_full_date[soon]`
- `test_step_date_is_none_without_a_full_date[2026-02-30]`
- `test_step_date_stops_at_the_last_date`
- `test_entry_rows_acme`
- `test_entry_rows_do_not_have_billed_entries`
- `test_entry_rows_unknown_client`
- `test_entry_without_a_rate_has_no_amount`
- `test_footer_text`
- `test_footer_text_of_the_spec`
- `test_footer_text_no_rows`
- `test_format_money`
- `test_columns_have_headings`
- `test_build_description_is_in_config_order`
- `test_build_description_keeps_end_marks_and_leftover`
- `test_build_description_empty_boxes`
- `test_build_description_unknown_category`
- `test_fill_boxes`
- `test_fill_boxes_with_leftover_and_repeated_label`
- `test_boxes_round_trip_for_all_sample_entries`
- `test_add_entry`
- `test_add_entry_errors_change_nothing[today--GuiError-Type the hours first]`
- `test_add_entry_errors_change_nothing[today-abc-ValueError-Not a valid number of hours]`
- `test_add_entry_errors_change_nothing[today-0-TimeEntryError-more than zero]`
- `test_add_entry_errors_change_nothing[13/45-2-ValueError-Not a valid date]`
- `test_edit_form`
- `test_edit_form_refuses_a_billed_entry`
- `test_edit_form_unknown_id`
- `test_edit_clients`
- `test_save_entry`
- `test_save_entry_without_a_change_keeps_the_entry`
- `test_save_entry_keeps_leftover_and_can_clear_the_boxes`
- `test_save_entry_error_changes_nothing`
- `test_delete_question`
- `test_delete_entry`
- `test_delete_entry_refuses_a_billed_entry`
- `test_pdf_folder`
- `test_message_is_one_line`
- `test_invoice_defaults_acme`
- `test_invoice_defaults_beta`
- `test_invoice_defaults_unknown_client`
- `test_build_invoice_and_live_summary`
- `test_build_invoice_uses_the_changed_boxes`
- `test_build_invoice_errors_are_shown[changes0-ValueError-Not a valid date]`
- `test_build_invoice_errors_are_shown[changes1-ValueError-Not a valid date]`
- `test_build_invoice_errors_are_shown[changes2-ValueError-Not a valid date]`
- `test_build_invoice_errors_are_shown[changes3-ValueError-Not a valid invoice number]`
- `test_build_invoice_errors_are_shown[changes4-ValueError-Not a valid invoice number]`
- `test_build_invoice_errors_are_shown[changes5-InvoiceError-already exists]`
- `test_build_invoice_errors_are_shown[changes6-InvoiceError-is after]`
- `test_build_invoice_errors_are_shown[changes7-InvoiceError-no unbilled]`
- `test_preview_invoice_changes_no_data`
- `test_finalize_gives_the_same_files_as_the_cli[beta]`
- `test_finalize_gives_the_same_files_as_the_cli[acme]`
- `test_finalize_takes_the_entries_out_of_the_main_list`
- `test_invoice_pdf_must_exist`
- `test_invoice_rows`
- `test_invoice_rows_unpaid_filter`
- `test_invoice_rows_client_filter`
- `test_mark_sent_and_paid`
- `test_void_invoice`
- `test_startup_with_clean_data`
- `test_startup_without_a_data_root`
- `test_startup_uses_the_environment_before_the_settings`
- `test_startup_with_a_live_lock_of_another_host`
- `test_startup_takes_a_lock_that_does_not_count`
- `test_startup_with_conflict_copies`
- `test_startup_with_a_short_pay_periods_file`
- `test_startup_with_entries_without_a_rate`
- `test_startup_accepts_a_time_without_a_zone`
- `test_backup_is_skipped_without_the_module`
- `test_backup_is_due_after_7_days[None-True]`
- `test_backup_is_due_after_7_days[age1-True]`
- `test_backup_is_due_after_7_days[age2-True]`
- `test_backup_is_due_after_7_days[age3-False]`
- `test_backup_is_due_after_7_days[age4-False]`
- `test_choose_data_root_writes_the_settings`
- `test_choose_data_root_needs_a_folder`
- `test_guilogic_does_not_import_tk`
- `test_gui_imports_without_a_display`

### `tests/test_importer.py`

- `test_classify_name_accepts_each_invoice_pattern[2026-10 - ACME Invoice.pdf-expected0]`
- `test_classify_name_accepts_each_invoice_pattern[2025-06 ACME Billing.pdf-expected1]`
- `test_classify_name_accepts_each_invoice_pattern[2026-11-25 - BETA Invoice.pdf-expected2]`
- `test_classify_name_accepts_each_invoice_pattern[2026-11-25 - BETA Invoice for Beta Example.pdf-expected3]`
- `test_classify_name_accepts_each_invoice_pattern[2025-06-30 ACME Invoice.pdf-expected4]`
- `test_classify_name_accepts_each_invoice_pattern[2026-12-01 - Gamma Example Invoice.PDF-expected5]`
- `test_classify_name_refuses_a_name_that_is_not_an_invoice[Gamma Example Travel Notes.pdf]`
- `test_classify_name_refuses_a_name_that_is_not_an_invoice[Contract 2026.pdf]`
- `test_classify_name_refuses_a_name_that_is_not_an_invoice[2026-12-01 - ACME Invoice - VOID.pdf]`
- `test_classify_name_refuses_a_name_that_is_not_an_invoice[2026-13 - ACME Invoice.pdf]`
- `test_classify_name_refuses_a_name_that_is_not_an_invoice[2026-02-30 - BETA Invoice.pdf]`
- `test_classify_name_refuses_a_name_that_is_not_an_invoice[2026-10 - ACME Invoice.docx]`
- `test_name_without_a_day_gives_the_last_day_of_the_month`
- `test_direct_round_trip`
- `test_agency_round_trip`
- `test_2025_layout_has_no_number_and_makes_the_year_file`
- `test_analysis_becomes_analyses`
- `test_fallback_reads_the_words_when_no_table_is_found[direct]`
- `test_fallback_reads_the_words_when_no_table_is_found[agency]`
- `test_many_pages_round_trip`
- `test_direct_pdf_without_a_date_line_uses_the_file_name_and_reports_it`
- `test_header_match_ignores_case_and_line_breaks`
- `test_pdf_without_a_known_table_is_a_failure`
- `test_bad_line_amount_needs_review_and_accept_warnings_imports_it`
- `test_total_that_is_not_the_sum_needs_review`
- `test_second_run_adds_nothing`
- `test_line_that_is_an_unbilled_entry_already_gets_the_invoice_and_no_copy`
- `test_dry_run_changes_no_file`
- `test_import_report_prints_the_last_report`
- `test_import_needs_a_data_root`
- `test_import_bad_input_is_a_one_line_error`
- `test_files_that_are_not_invoices_are_listed_and_not_imported`
- `test_client_option_gives_the_client_of_a_file_in_another_folder`
- `test_dates_in_two_months_only_warn`
- `test_numbering_report_flags_a_duplicate_and_a_gap_and_changes_no_number`
- `test_numbering_report_does_not_count_void_invoices_or_empty_numbers`
- `test_rate_change_points`
- `test_seed_rates_adds_change_points_and_never_overwrites_a_row`
- `test_move_agency_dry_run_lists_the_moves_and_changes_nothing`
- `test_move_agency_uses_the_configured_folder_and_literal_file_label`
- `test_move_agency_refuses_missing_or_ambiguous_agency_clients[0]`
- `test_move_agency_refuses_missing_or_ambiguous_agency_clients[2]`
- `test_move_agency_moves_only_the_invoice_pdfs`
- `test_move_agency_updates_pdf_path_and_a_second_run_moves_nothing`
- `test_move_agency_without_yes_and_without_dry_run_is_refused`
- `test_move_agency_does_not_replace_a_file_that_is_at_the_target`
- `test_move_agency_puts_the_files_back_when_the_write_fails`
- `test_move_agency_needs_a_data_root`
- `test_sheets_adds_the_new_rows_once`
- `test_sheets_normalizes_descriptions_to_plural_labels`
- `test_sheets_reports_a_mismatch_of_hours_and_of_amount`
- `test_sheets_reports_an_old_date_that_has_no_entry_or_no_row`
- `test_sheets_accepts_a_row_that_is_out_of_date_order`
- `test_sheets_client_without_an_imported_invoice_gets_all_rows`
- `test_sheets_bad_input_is_an_error`
- `test_cli_import_sheets`
- `test_cli_import_sheets_bad_arguments`

### `tests/test_invoicing.py`

- `test_two_entries_on_one_day_give_one_line`
- `test_header_of_a_draft`
- `test_same_category_on_one_day_is_joined`
- `test_mixed_rate_invoice`
- `test_cent_rounding`
- `test_half_cent_rounds_up`
- `test_period_limits_are_included_and_billed_entries_are_not`
- `test_zero_entries_is_an_error`
- `test_entry_without_rate_is_an_error_that_lists_the_entries`
- `test_start_after_end_is_an_error`
- `test_unknown_client`
- `test_client_object_is_accepted`
- `test_finalize_writes_the_pdf_the_row_and_the_stamps`
- `test_finalize_mixed_rate_writes_an_empty_rate`
- `test_finalize_refuses_an_existing_target_file`
- `test_failed_write_deletes_the_pdf_and_restores_the_files[invoices.csv]`
- `test_failed_write_deletes_the_pdf_and_restores_the_files[2026.csv]`
- `test_finalize_refuses_a_draft_that_is_not_current`
- `test_finalize_refuses_an_entry_that_was_billed_after_the_draft`
- `test_void_clears_the_stamps_and_renames_the_pdf`
- `test_void_of_an_invoice_without_a_pdf_file`
- `test_failed_void_restores_the_files_and_the_pdf_name`
- `test_preview_changes_no_data_and_writes_to_the_temporary_folder`
- `test_mark_sent_and_mark_paid`
- `test_list_invoices`
- `test_find_invoice_by_id_and_by_number`
- `test_build_changes_no_file`

### `tests/test_launchers.py`

- `test_cmd_launcher_command_lines`
- `test_sh_launcher_command_lines`
- `test_sh_launcher_is_executable`
- `test_gui_script_entry`
- `test_gui_entry_point_exists`
- `test_readme_has_command[inv init --data-root]`
- `test_readme_has_command[inv add]`
- `test_readme_has_command[inv list]`
- `test_readme_has_command[inv edit]`
- `test_readme_has_command[inv rm]`
- `test_readme_has_command[inv invoice ]`
- `test_readme_has_command[inv invoices]`
- `test_readme_has_command[inv sent]`
- `test_readme_has_command[inv paid]`
- `test_readme_has_command[inv void]`
- `test_readme_has_command[inv sql]`
- `test_readme_has_command[inv shell]`
- `test_readme_has_command[inv import pdfs]`
- `test_readme_has_command[inv import sheets]`
- `test_readme_has_command[inv import report]`
- `test_readme_has_command[inv import move-agency]`
- `test_readme_has_command[inv doctor]`
- `test_readme_has_command[inv backup]`
- `test_readme_has_command[inv gui]`
- `test_readme_has_topic[uv sync]`
- `test_readme_has_topic[<data_root>]`
- `test_readme_has_topic[Invoicing.cmd]`
- `test_readme_has_topic[invoicing.sh]`
- `test_readme_has_topic[shortcut]`
- `test_readme_has_topic[config.yaml]`
- `test_readme_has_topic[INVOICING_DATA_ROOT]`
- `test_readme_has_topic[rclone]`
- `test_readme_has_topic[onedrive]`
- `test_readme_has_config_key[me:]`
- `test_readme_has_config_key[categories:]`
- `test_readme_has_config_key[clients:]`
- `test_readme_has_config_key[cadence]`
- `test_readme_has_config_key[layout]`
- `test_readme_has_config_key[for_line]`

### `tests/test_numbering.py`

- `test_sample_history`
- `test_duplicates_and_gaps`
- `test_unnumbered_history_gives_number_start`
- `test_no_history_gives_number_start`
- `test_other_client_is_not_counted`
- `test_void_number_is_never_reused`
- `test_unknown_client`
- `test_override_that_exists_is_rejected`
- `test_override_of_other_client_number_is_accepted`
- `test_override_of_void_number_is_accepted`
- `test_override_with_gap_is_accepted`
- `test_override_must_be_a_positive_integer[0]`
- `test_override_must_be_a_positive_integer[-1]`
- `test_override_must_be_a_positive_integer[True]`
- `test_override_must_be_a_positive_integer[3]`

### `tests/test_pdf.py`

- `test_direct_round_trip`
- `test_agency_round_trip`
- `test_direct_many_pages`
- `test_agency_many_pages`
- `test_draft_watermark`
- `test_draft_watermark_on_each_page`
- `test_smart_quotes_and_em_dash`
- `test_empty_number_omits_the_number_line`
- `test_lines_can_come_from_the_invoice`
- `test_no_lines_is_an_error`
- `test_render_does_not_use_the_current_directory`
- `test_render_replaces_the_file_and_leaves_no_temporary_file`
- `test_failed_render_keeps_the_old_file`
- `test_format_hours[0.5-0.5]`
- `test_format_hours[0.50-0.5]`
- `test_format_hours[3-3]`
- `test_format_hours[3.00-3]`
- `test_format_hours[2.5-2.5]`
- `test_format_hours[10-10]`
- `test_format_hours[100.0-100]`
- `test_format_hours[0-0]`
- `test_format_hours[0.25-0.25]`
- `test_format_money[3040-$3,040.00]`
- `test_format_money[95-$95.00]`
- `test_format_money[0-$0.00]`
- `test_format_money[2469135.781-$2,469,135.78]`
- `test_format_money[0.005-$0.01]`
- `test_format_money[-25--$25.00]`
- `test_format_date_has_no_leading_zeros`
- `test_format_for_line_fills_the_placeholders`
- `test_open_path_uses_the_given_opener`
- `test_default_opener_for_each_system`

### `tests/test_periods.py`

- `test_load_pay_periods`
- `test_load_pay_periods_bad_date`
- `test_schedule_end`
- `test_monthly_previous_month_is_whole_month`
- `test_monthly_current_month_ends_today`
- `test_monthly_on_last_day_of_month`
- `test_monthly_december_and_leap_february`
- `test_monthly_no_unbilled_anchor_is_today`
- `test_monthly_has_no_pay_date`
- `test_pay_periods_middle_of_period`
- `test_pay_periods_earlier_period_is_whole_period`
- `test_pay_periods_no_unbilled_anchor_is_today`
- `test_pay_periods_accepts_any_iterable`
- `test_pay_periods_2027_is_extrapolated`
- `test_pay_periods_first_extrapolated_period`
- `test_pay_periods_extrapolated_today_as_anchor`
- `test_pay_periods_before_the_schedule`
- `test_pay_periods_empty_schedule`
- `test_pay_periods_gap_in_schedule`
- `test_unknown_cadence`

### `tests/test_plan_preflight.py / PreflightCliTests`

- `test_all_checks_only_active_folders_with_steps`
- `test_bad_input_exits_two`
- `test_clean_and_done_fixtures_pass`
- `test_lane_fails_with_gate_of_independent_step`
- `test_note_is_counted_but_visible_only_on_request`
- `test_overlap_fails_with_gate_of_one_member`

### `tests/test_plan_preflight.py / GraphTests`

- `test_ancestor_of_only_one_member_cannot_witness_a_conflict`
- `test_block_inline_and_quoted_values_parse_the_same`
- `test_dependency_cycle_gets_a_diagnostic`
- `test_done_or_unknown_dependencies_do_not_connect_live_steps`
- `test_segment_overlap`
- `test_transitively_ordered_pairs_are_ignored`

### `tests/test_rates.py`

- `test_rate_before_and_after_a_rate_change`
- `test_rate_and_amount_are_decimal`
- `test_entry_before_the_first_rate_row_has_null_rate`
- `test_each_client_uses_its_own_rates`

### `tests/test_secret_guard.py / TestRules`

- `test_each_rule`
- `test_generic_formats`
- `test_generic_needs_length_and_entropy`
- `test_placeholders`
- `test_private_key_kinds`

### `tests/test_secret_guard.py / TestExceptions`

- `test_allow_entry_needs_reason`
- `test_fingerprint_allow`
- `test_inline_allow_needs_reason`

### `tests/test_secret_guard.py / TestFiles`

- `test_binary_file`
- `test_forbidden_names`
- `test_large_file`
- `test_npmrc_with_token`
- `test_unreadable_file`

### `tests/test_secret_guard.py / TestModes`

- `test_bad_range_and_not_a_repo`
- `test_history`
- `test_new_ref`
- `test_range_added_and_removed`
- `test_range_forbidden_file_and_spaces`
- `test_staged`
- `test_tracked`

### `tests/test_secret_guard.py / TestRedaction`

- `test_secret_never_printed`

### `tests/test_settings.py`

- `test_settings_path_is_isolated`
- `test_env_beats_settings_yaml`
- `test_settings_yaml_written_and_read_back`
- `test_empty_env_is_ignored`
- `test_missing_data_root_gives_clear_error`
- `test_settings_file_without_data_root_gives_clear_error`
- `test_bad_settings_yaml_gives_one_line_error`
- `test_last_client_is_kept`
- `test_init_skeleton_creates_files`
- `test_config_template_is_valid_yaml_with_placeholders`
- `test_init_skeleton_never_overwrites`
- `test_inv_init_creates_skeleton_and_is_idempotent`
- `test_inv_init_reports_error_in_one_line`
- `test_data_root_fixture`
- `test_today_fixture`
- `test_sample_rates_and_pay_periods`
- `test_sample_invoices_and_time`

### `tests/test_store.py`

- `test_write_format_is_utf8_without_bom_and_lf`
- `test_write_and_read_round_trip`
- `test_header_can_be_one_line_with_commas`
- `test_missing_key_and_none_become_empty`
- `test_unknown_column_is_an_error_and_keeps_the_old_file`
- `test_read_sample_time_file`
- `test_old_file_stays_complete_if_the_write_fails_half_way`
- `test_retry_passes_after_3_permission_errors`
- `test_retry_gives_an_error_after_6_permission_errors`
- `test_header_mismatch_is_an_error_that_names_the_file`
- `test_missing_file_is_an_error_that_names_the_file`
- `test_row_with_wrong_column_count_is_an_error`
- `test_read_accepts_a_bom`
- `test_append_creates_the_file_with_the_header`
- `test_append_keeps_the_rows_that_exist`
- `test_append_to_a_file_with_a_wrong_header_changes_nothing`
- `test_lock_is_created_when_absent`
- `test_lock_take_over_for_a_dead_pid_on_the_same_host`
- `test_live_lock_on_the_same_host_gives_a_warning`
- `test_recent_lock_of_another_host_gives_a_warning`
- `test_force_takes_a_recent_lock_of_another_host`
- `test_old_lock_is_taken_over`
- `test_lock_of_this_process_is_kept`
- `test_lock_file_that_cannot_be_read_is_replaced`
- `test_release_removes_only_the_lock_of_this_process`
- `test_default_clock_host_and_pid`
- `test_pid_is_alive`
- `test_sample_data_has_no_conflict_copies`
- `test_conflict_copy_names`
- `test_normal_year_file_is_not_a_conflict_copy`
- `test_missing_folder_has_no_conflict_copies`
- `test_store_does_not_use_binary_fractions_type`

### `tests/test_template_smoke.py / FreshCopyTest`

- `test_fresh_copy_passes_fails_and_passes_again`

### `tests/test_template_smoke.py / OldCopyTest`

- `test_old_copy_matches_after_adopt_apply`

### `tests/test_timeentries.py`

- `test_add_writes_a_row_in_the_file_of_the_year`
- `test_add_creates_the_file_of_a_new_year`
- `test_add_ids_are_different`
- `test_add_to_a_client_that_is_not_active`
- `test_add_unknown_client_is_an_error`
- `test_add_unknown_category_is_an_error`
- `test_add_hours_must_be_more_than_zero[hours0]`
- `test_add_hours_must_be_more_than_zero[hours1]`
- `test_add_hours_must_be_more_than_zero[hours2]`
- `test_add_refuses_float_hours`
- `test_format_hours[hours0-3.0]`
- `test_format_hours[hours1-2.5]`
- `test_format_hours[hours2-2.5]`
- `test_format_hours[hours3-0.25]`
- `test_format_hours[hours4-2.33]`
- `test_format_hours[hours5-2.34]`
- `test_format_hours[hours6-10.0]`
- `test_sections_and_free_text_give_the_same_description`
- `test_build_description_joins_text_and_sections`
- `test_list_shows_unbilled_rows_only_by_default`
- `test_list_with_billed_rows`
- `test_list_filters`
- `test_list_reads_all_year_files_but_not_conflict_copies`
- `test_edit_changes_the_row_in_place`
- `test_edit_with_no_description_input_keeps_the_description`
- `test_edit_moves_the_row_to_the_file_of_the_new_year`
- `test_edit_refuses_a_billed_row`
- `test_edit_unknown_id_is_an_error`
- `test_remove_deletes_the_row`
- `test_remove_refuses_a_billed_row`
- `test_a_write_keeps_the_file_format`

### `tests/test_workflow.py / WorkflowRules`

- `test_ci_profile`
- `test_guard_steps`
- `test_job_name`
- `test_no_continue_on_error`
- `test_no_paths_filter`
- `test_pinned_uses`
- `test_read_only`
- `test_triggers`
