// Generated from services/api/openapi/api-v1.json. Do not edit: npm run api:generate

export interface paths {
    "/api/v1/activity": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * List Events
         * @description Single entries, newest first.
         */
        get: operations["activity_list_events"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/activity/{event_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Event */
        get: operations["activity_get_event"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/activity/{event_id}/undo": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Preview Activity Undo
         * @description What undoing this entry would do. A 409 has the reason, as ``undo`` of the entry has it.
         */
        get: operations["activity_preview_activity_undo"];
        put?: never;
        /**
         * Undo Activity
         * @description Undoes the entry with a new one. The present values are checked again.
         */
        post: operations["activity_undo_activity"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/activity/choices": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Activity Choices
         * @description The numbers behind "Who", with the other filters applied.
         */
        get: operations["activity_get_activity_choices"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/activity/days": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * List Activity Days
         * @description The list of the Activity page: the newest 7 days that have something, at most 100 groups.
         *
         *     ``before`` is ``older`` of the part above it.
         */
        get: operations["activity_list_activity_days"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/activity/groups": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * List Groups
         * @description Entries grouped per request; ``total``, ``limit`` and ``offset`` count groups.
         */
        get: operations["activity_list_groups"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/activity/new": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * List New Activity
         * @description What was written after ``newest_recorded_at`` of the list, whatever time it shows.
         *
         *     Without ``recorded_after``: everything, because the history was empty.
         */
        get: operations["activity_list_new_activity"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/activity/suggestions": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Suggest Activity Items
         * @description Up to 5 things in the history with this in their name or code, for ``item_id``.
         */
        get: operations["activity_suggest_activity_items"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/ask": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Ask Question */
        post: operations["ai_ask_question"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/ask/{run_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Answer */
        get: operations["ai_get_answer"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/ask/filters": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Apply Filters
         * @description Runs filters the owner edited. Works without AI.
         */
        post: operations["ai_apply_filters"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/automatic-tags/keep": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Keep Automatic Tags */
        post: operations["ai_keep_automatic_tags"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/automatic-tags/put-back": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Put Back Automatic Tags */
        post: operations["ai_put_back_automatic_tags"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/automatic-tags/undo": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Undo Automatic Tags */
        post: operations["ai_undo_automatic_tags"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/changes/{change_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Library Change */
        get: operations["ai_get_library_change"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/changes/{change_id}/accept": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Accept Library Change */
        post: operations["ai_accept_library_change"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/changes/{change_id}/panels/close": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Close Change Panel
         * @description Closing the last open panel ends a change that nobody decided about.
         */
        post: operations["ai_close_change_panel"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/changes/{change_id}/panels/open": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Open Change Panel */
        post: operations["ai_open_change_panel"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/changes/{change_id}/turn-down": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Turn Down Library Change */
        post: operations["ai_turn_down_library_change"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/changes/{change_id}/undo": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Undo Library Change
         * @description Takes back only what it added and nobody changed since.
         */
        post: operations["ai_undo_library_change"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/controls": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Controls */
        get: operations["ai_get_controls"];
        /** Update Controls */
        put: operations["ai_update_controls"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/descriptions/{suggestion_id}/decide": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Decide Description */
        post: operations["ai_decide_description"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/detection": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Detection */
        get: operations["ai_get_detection"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/detection/attempts/{attempt_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Coverage
         * @description How much of one print was checked, also after it ended.
         */
        get: operations["ai_get_coverage"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/detection/page": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Detection Page
         * @description Everything on the page Camera detection.
         */
        get: operations["ai_get_detection_page"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/detection/prints/{attempt_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Print Coverage
         * @description The one place with a percentage: for Printer, Alerts and the print check.
         */
        get: operations["ai_get_print_coverage"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/detection/samples": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * List Samples
         * @description The evidence sequence, newest first.
         */
        get: operations["ai_list_samples"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/detection/samples/{sample_id}/frame": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Sample Frame */
        get: operations["ai_get_sample_frame"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/detection/settings": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Update Detection Settings */
        put: operations["ai_update_detection_settings"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/detection/switch": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /**
         * Switch Detection
         * @description Refused with a ``DetectionBlock`` as its code, such as ``trial_needed``.
         */
        put: operations["ai_switch_detection"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/detection/try-again": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Try Detection Again
         * @description One attempt with the newest picture.
         */
        post: operations["ai_try_detection_again"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/latest-runs": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Latest Runs */
        get: operations["ai_get_latest_runs"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/meaning": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Search By Meaning
         * @description At most 6 models, without those that the word search finds.
         */
        get: operations["ai_search_by_meaning"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/models/{model_id}/description": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Suggest Description */
        post: operations["ai_suggest_description"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/models/{model_id}/suggestions": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Suggestions Of Model */
        get: operations["ai_get_suggestions_of_model"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/models/{model_id}/summary": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Summary */
        get: operations["ai_get_summary"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/proposals": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Proposals */
        get: operations["ai_list_proposals"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/proposals/{proposal_id}/accept": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Accept Proposal */
        post: operations["ai_accept_proposal"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/proposals/{proposal_id}/reject": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Reject Proposal */
        post: operations["ai_reject_proposal"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/proposals/{proposal_id}/undo": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Undo Proposal */
        post: operations["ai_undo_proposal"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/proposals/decisions": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Decide Proposals */
        post: operations["ai_decide_proposals"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/questions": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Ask Question About */
        post: operations["ai_ask_question_about"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/questions/{run_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Question
         * @description Asked for every second while it is made; later the same answer again, without a new run.
         */
        get: operations["ai_get_question"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/questions/{run_id}/cancel": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Cancel Question */
        post: operations["ai_cancel_question"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/runs": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Runs */
        get: operations["ai_list_runs"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/runs/{run_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Run */
        get: operations["ai_get_run"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/runs/{run_id}/cancel": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Cancel Run */
        post: operations["ai_cancel_run"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/runs/{run_id}/continue": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Continue Run
         * @description A new run for the models that weren't done. It names the first one.
         */
        post: operations["ai_continue_run"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/runs/{run_id}/details": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Run Details */
        get: operations["ai_get_run_details"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/runs/{run_id}/retry": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Retry Run */
        post: operations["ai_retry_run"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/runs/put-back": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Put Back Runs
         * @description Undo of cancelling: the same runs, in their old place, with their old 24 hours.
         */
        post: operations["ai_put_back_runs"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/saved-prints": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Saved Prints */
        get: operations["ai_list_saved_prints"];
        put?: never;
        /**
         * Save Next Print
         * @description Refused with a ``SaveBlock`` as its code.
         */
        post: operations["ai_save_next_print"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/saved-prints/{saved_print_id}/delete": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Delete Saved Pictures */
        post: operations["ai_delete_saved_pictures"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/saved-prints/{saved_print_id}/stop": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Stop Saving Print
         * @description Stops saving pictures. The print itself goes on: nothing is sent to a printer.
         */
        post: operations["ai_stop_saving_print"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/settings": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Ai Settings */
        get: operations["ai_get_ai_settings"];
        /** Update Ai Settings */
        put: operations["ai_update_ai_settings"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/status": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Status */
        get: operations["ai_get_status"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/status/check": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Check Status
         * @description Tries the AI now, including one small test reply.
         */
        post: operations["ai_check_status"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/suggestions": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Request Suggestions */
        post: operations["ai_request_suggestions"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/tag-runs": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Suggest Tags
         * @description One request is one run, whatever the number of models. Rules answer at once.
         */
        post: operations["ai_suggest_tags"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/tag-runs/preview": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Preview Tag Run
         * @description How many models and how long, for the question before a run.
         */
        get: operations["ai_preview_tag_run"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/tag-suggestions": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * List Tag Suggestions
         * @description Per model, the newest suggestion first, in a model AI before rules.
         */
        get: operations["ai_list_tag_suggestions"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/tag-suggestions/allow-again": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Allow Tags Again */
        post: operations["ai_allow_tags_again"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/tag-suggestions/decide": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Decide Tag Suggestions
         * @description Each is saved by itself, so some can fail.
         */
        post: operations["ai_decide_tag_suggestions"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/test": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Test Connection
         * @description Four steps, at most 30 seconds together. Takes no turn (``turns``).
         */
        post: operations["ai_test_connection"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/trial": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Trial Page
         * @description The trial with a result and the new one beside it, with all three sensitivities.
         */
        get: operations["ai_get_trial_page"];
        put?: never;
        /** Start New Trial */
        post: operations["ai_start_new_trial"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/trial/{trial_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        /**
         * Remove Trial
         * @description Its pictures and result go for good. Detection stays as it is.
         */
        delete: operations["ai_remove_trial"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/trial/{trial_id}/labels": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Label Trial Pictures */
        put: operations["ai_label_trial_pictures"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/trial/{trial_id}/mistakes": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Trial Mistakes */
        get: operations["ai_list_trial_mistakes"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/trial/{trial_id}/pictures": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * List Trial Pictures
         * @description In the order of the trial.
         */
        get: operations["ai_list_trial_pictures"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/trial/{trial_id}/pictures/{picture_id}/file": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Trial Picture File */
        get: operations["ai_get_trial_picture_file"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/trial/{trial_id}/pictures/delete": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Delete Trial Pictures
         * @description For good, exactly these files.
         */
        post: operations["ai_delete_trial_pictures"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/trial/{trial_id}/pictures/from-alert": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Add Pictures Of Alert */
        post: operations["ai_add_pictures_of_alert"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/trial/{trial_id}/pictures/from-saved-print": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Add Pictures Of Saved Print */
        post: operations["ai_add_pictures_of_saved_print"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/trial/{trial_id}/pictures/leave-out": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Leave Out Trial Pictures */
        post: operations["ai_leave_out_trial_pictures"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/trial/{trial_id}/pictures/put-back": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Put Back Trial Pictures */
        post: operations["ai_put_back_trial_pictures"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/trial/{trial_id}/pictures/remove-new": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Remove New Trial Pictures
         * @description For "Remove all": the pictures that weren't in a run yet. ``put-back`` undoes it.
         */
        post: operations["ai_remove_new_trial_pictures"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/trial/{trial_id}/run": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Run Trial Again
         * @description Refused with a ``TrialBlock`` as its code.
         */
        post: operations["ai_run_trial_again"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/trial/{trial_id}/run/cancel": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Cancel Trial Run */
        post: operations["ai_cancel_trial_run"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/trial/{trial_id}/run/continue": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Continue Trial Run */
        post: operations["ai_continue_trial_run"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/trials": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Trials */
        get: operations["ai_list_trials"];
        put?: never;
        /** Create Trial */
        post: operations["ai_create_trial"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/trials/{trial_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Trial */
        get: operations["ai_get_trial"];
        put?: never;
        post?: never;
        /** Delete Trial */
        delete: operations["ai_delete_trial"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/trials/{trial_id}/run": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Run Trial */
        post: operations["ai_run_trial"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/uploads/trials/{trial_id}/frames": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Add Trial Frame
         * @description One labelled frame; ``expected`` is left out for a fine one.
         */
        post: operations["ai_add_trial_frame"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/uploads/trials/{trial_id}/pictures": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Upload Trial Picture
         * @description One file. A picture that isn't used is an answer too, with its reason.
         */
        post: operations["ai_upload_trial_picture"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/alerts": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Alerts */
        get: operations["alerts_list_alerts"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/alerts/{alert_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Alert */
        get: operations["alerts_get_alert"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/alerts/{alert_id}/answer": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Answer Alert */
        post: operations["alerts_answer_alert"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/alerts/{alert_id}/pictures/delete": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Delete Alert Pictures
         * @description For good. The alert, its times and its answer stay.
         */
        post: operations["alerts_delete_alert_pictures"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/alerts/{alert_id}/seen": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Set Alert Seen */
        put: operations["alerts_set_alert_seen"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/alerts/kinds": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Alert Kinds */
        get: operations["alerts_list_alert_kinds"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/alerts/kinds/{kind}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Set Alert Kind */
        put: operations["alerts_set_alert_kind"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/alerts/marks": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Mark Alerts
         * @description Seen or new, for one, a selection or all. Takes the place of the two ``seen`` routes.
         */
        post: operations["alerts_mark_alerts"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/alerts/picture-keeping": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Picture Keeping */
        get: operations["alerts_get_picture_keeping"];
        /** Set Picture Keeping */
        put: operations["alerts_set_picture_keeping"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/alerts/picture-keeping/preview": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Preview Picture Keeping
         * @description What a shorter time would delete now. Changes nothing.
         */
        get: operations["alerts_preview_picture_keeping"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/alerts/pictures/{picture_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Alert Picture */
        get: operations["alerts_get_alert_picture"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/alerts/seen": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Mark All Alerts Seen */
        post: operations["alerts_mark_all_alerts_seen"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/alerts/summary": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Alert Summary */
        get: operations["alerts_get_alert_summary"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/auth/change-password": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Change Password
         * @description Ends every session and starts a new one for this device.
         *
         *     The outcome stays with the key after the session that asked has ended, for the look-up of
         *     ``/system/saves``.
         */
        post: operations["auth_change_password"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/auth/session": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Read Session */
        get: operations["auth_read_session"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/auth/setup": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Set Up
         * @description Saves the first password, or the one after a reset, and signs in.
         *
         *     A repeat of a finished setup is answered with the state of this browser: signed out, unless it
         *     got the first answer.
         */
        post: operations["auth_set_up"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/auth/setup/{key}/outcome": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Look Up Setup
         * @description For a setup that got no answer. Needs no session, and never gives one.
         */
        post: operations["auth_look_up_setup"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/auth/sign-in": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Sign In */
        post: operations["auth_sign_in"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/auth/sign-out": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Sign Out
         * @description Repeatable: signing out without a live session changes nothing.
         */
        post: operations["auth_sign_out"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/auth/sign-out-everywhere": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Sign Out Everywhere */
        post: operations["auth_sign_out_everywhere"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/catalogue/archive": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Archive
         * @description Archives models or puts them back. One that is printing now is refused, the others go on.
         */
        post: operations["catalogue_archive"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/catalogue/choices": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Choices
         * @description Every choice of the filters, with what it would leave of the list.
         */
        get: operations["catalogue_get_choices"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/catalogue/compare": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Compare Revisions
         * @description Two revisions, of one model or of two.
         */
        get: operations["catalogue_compare_revisions"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/catalogue/contents": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Contents
         * @description The contents list beside the grid, with all its numbers.
         */
        get: operations["catalogue_get_contents"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/catalogue/facts": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Facts
         * @description What fills in on the tiles after the list itself.
         */
        get: operations["catalogue_get_facts"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/catalogue/fits": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Fits
         * @description "Fits filament on hand" for the models that pass the other filters.
         */
        get: operations["catalogue_get_fits"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/catalogue/fits/check-again": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Check Again
         * @description Checks only these models, so each of them gets more time.
         *
         *     It changes nothing. It takes a key because every POST of the app does: the page can then look
         *     up an answer that got lost.
         */
        post: operations["catalogue_check_again"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/catalogue/grams": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Grams
         * @description The rows of the filter "Filament needed".
         */
        get: operations["catalogue_get_grams"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/catalogue/models": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Models */
        get: operations["catalogue_list_models"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/catalogue/models/{model_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        /**
         * Delete Model
         * @description Deletes an archived model for good, completely or not at all. It has no undo.
         */
        delete: operations["catalogue_delete_model"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/catalogue/models/{model_id}/deletion": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Deletion
         * @description What deleting it for good removes and what stays, and why it isn't possible now.
         */
        get: operations["catalogue_get_deletion"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/catalogue/models/{model_id}/files": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Model Files */
        get: operations["catalogue_get_model_files"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/catalogue/models/{model_id}/page": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Model Page
         * @description Everything above the prints and the files. ``rev`` only changes which revision is shown.
         */
        get: operations["catalogue_get_model_page"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/catalogue/revisions/{revision_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        /**
         * Delete Revision
         * @description Only without prints, without a place in the plan, and never the last one.
         */
        delete: operations["catalogue_delete_revision"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/catalogue/slots": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Slots
         * @description What is in the printer now, for "Only spools in the printer".
         */
        get: operations["catalogue_get_slots"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/catalogue/suggestions": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Suggestions */
        get: operations["catalogue_get_suggestions"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/filament": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * List Filament
         * @description Every spool that matches, with the counts of the filters and what is in the way.
         */
        get: operations["filament_list_filament"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/filament/labels/printed": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Mark Labels Printed
         * @description The print window opened with these labels.
         */
        post: operations["filament_mark_labels_printed"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/filament/new-spool": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get New Spool
         * @description What the form for a new spool starts with.
         */
        get: operations["filament_get_new_spool"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/filament/new-spool/filament-left": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Preview Filament Left
         * @description What the two weights of a spool that is being added give.
         */
        get: operations["filament_preview_filament_left"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/filament/slots": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Slots
         * @description What is in the printer that is followed. Without one there is only the spool holder.
         */
        get: operations["filament_get_slots"];
        /** Change Slot */
        put: operations["filament_change_slot"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/filament/slots/colour-answer": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /**
         * Answer Slot Colour
         * @description The spool is right, although the printer reports another colour there.
         */
        put: operations["filament_answer_slot_colour"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/filament/slots/late-swap": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Move Late Swap
         * @description Moves the grams of confirmed prints to the spool that was in the slot after all.
         */
        post: operations["filament_move_late_swap"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/filament/slots/late-swap/preview": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Preview Late Swap
         * @description Both spools before and after the move. The three lists name one print at each place.
         */
        get: operations["filament_preview_late_swap"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/filament/slots/preview": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Preview Slot Change
         * @description Which prints get another or a second spool. Stores nothing.
         */
        post: operations["filament_preview_slot_change"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/filament/spools/{spool_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Spool Page
         * @description The figures of one spool. Its description is at ``GET /spools/{spool_id}``.
         */
        get: operations["filament_get_spool_page"];
        put?: never;
        post?: never;
        /**
         * Delete Spool
         * @description For good: only a used up spool that no print used (``SpoolPage.can_be_deleted``).
         */
        delete: operations["filament_delete_spool"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/filament/spools/{spool_id}/adjustments/preview": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Preview Adjustment
         * @description What adding or throwing away would leave.
         */
        get: operations["filament_preview_adjustment"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/filament/spools/{spool_id}/history": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * List Spool History
         * @description What went on and off, newest first.
         */
        get: operations["filament_list_spool_history"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/filament/spools/{spool_id}/use-again": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Use Spool Again */
        post: operations["filament_use_spool_again"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/filament/spools/{spool_id}/weigh-ins": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Add Weigh In
         * @description 409 ``question_changed`` with a new preview when another question applies by now.
         */
        post: operations["filament_add_weigh_in"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/filament/spools/{spool_id}/weigh-ins/preview": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Preview Weigh In
         * @description What saving would do, and the question that comes with it. Stores nothing.
         */
        post: operations["filament_preview_weigh_in"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/filament/undo/{event_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Undo Entry
         * @description Undoes an entry about filament, together with the others of the same step.
         */
        post: operations["filament_undo_entry"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/filament/undo/{event_id}/preview": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Preview Undo
         * @description The amounts before and after, or the refusal. Stores nothing.
         */
        post: operations["filament_preview_undo"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/filament/used-up": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Mark Used Up
         * @description All of these spools, or none.
         */
        post: operations["filament_mark_used_up"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/filament/weigh/next": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Spool To Weigh
         * @description The spool to suggest. With ``not``, the spools weighed since the drawer opened, the one for
         *     "Save and weigh next".
         */
        get: operations["filament_get_spool_to_weigh"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/estimates/{estimate_id}/accept": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Accept Estimate */
        post: operations["imports_accept_estimate"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/figures/{estimate_id}/choose-value": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Choose Figure Value
         * @description One of two totals or print times that the file gives.
         */
        post: operations["imports_choose_figure_value"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/figures/{estimate_id}/confirm": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Confirm Figures
         * @description "I sliced the plate as it is now". 409 `outcome_changed` when the page is out of date.
         */
        post: operations["imports_confirm_figures"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/figures/{estimate_id}/shape-answer": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Answer Shape Question
         * @description "Is this the shape you sliced?"
         */
        post: operations["imports_answer_shape_question"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/figures/{estimate_id}/use": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Use Figures
         * @description "Use these figures". Only current ones can be used.
         */
        post: operations["imports_use_figures"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/files": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * List Import Files
         * @description All imports. The counts per status follow the other filters.
         */
        get: operations["imports_list_import_files"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/files/{import_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Import File */
        get: operations["imports_get_import_file"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/files/{import_id}/add": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Add Import
         * @description Files everything in one step, or nothing. 409 `outcome_changed` when it would do something
         *     else than the page showed.
         */
        post: operations["imports_add_import"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/files/{import_id}/draft": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        /**
         * Change Import Draft
         * @description Saves what the owner typed or chose, and works everything out again.
         */
        patch: operations["imports_change_import_draft"];
        trace?: never;
    };
    "/api/v1/imports/files/{import_id}/keep-apart": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Keep Imports Apart
         * @description "Keep them apart": the files that go with this one become imports of their own.
         */
        post: operations["imports_keep_imports_apart"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/files/{import_id}/read-again": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Read Import Again */
        post: operations["imports_read_import_again"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/files/{import_id}/take-back": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Take Back Import
         * @description "Undo" of adding: the file waits for the owner again.
         */
        post: operations["imports_take_back_import"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/files/{import_id}/undo-replacement": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Undo Import Replacement */
        post: operations["imports_undo_import_replacement"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/files/discard": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Discard Imports
         * @description Also for a file that waits or is being read, and to take a row out of the list.
         */
        post: operations["imports_discard_imports"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/files/put-back": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Put Back Imports
         * @description "Undo" of discarding, as long as the bytes are there.
         */
        post: operations["imports_put_back_imports"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/folders": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Folders */
        get: operations["imports_list_folders"];
        put?: never;
        /** Watch Folder */
        post: operations["imports_watch_folder"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/folders/{folder_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Folder */
        get: operations["imports_get_folder"];
        put?: never;
        post?: never;
        /** Unwatch Folder */
        delete: operations["imports_unwatch_folder"];
        options?: never;
        head?: never;
        /** Change Folder */
        patch: operations["imports_change_folder"];
        trace?: never;
    };
    "/api/v1/imports/folders/{folder_id}/answer": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Answer Folder Question */
        post: operations["imports_answer_folder_question"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/folders/{folder_id}/check": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Check Folder */
        post: operations["imports_check_folder"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/folders/{folder_id}/end-check": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** End Folder Check */
        post: operations["imports_end_folder_check"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/folders/{folder_id}/files/{file_id}/place": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Set Folder File Place */
        post: operations["imports_set_folder_file_place"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/folders/{folder_id}/first-look": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get First Look */
        get: operations["imports_get_first_look"];
        put?: never;
        post?: never;
        /** Drop First Look */
        delete: operations["imports_drop_first_look"];
        options?: never;
        head?: never;
        /** Choose In First Look */
        patch: operations["imports_choose_in_first_look"];
        trace?: never;
    };
    "/api/v1/imports/folders/{folder_id}/first-look/add": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Add From First Look */
        post: operations["imports_add_from_first_look"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/folders/{folder_id}/known-files": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * List Known Folder Files
         * @description "Already in your library".
         */
        get: operations["imports_list_known_folder_files"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/folders/{folder_id}/left-out": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Left Out Files */
        get: operations["imports_list_left_out_files"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/folders/{folder_id}/left-out/{left_out_id}/bring-back": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Bring Back Folder File */
        post: operations["imports_bring_back_folder_file"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/folders/{folder_id}/new-files": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List New Folder Files */
        get: operations["imports_list_new_folder_files"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/folders/check": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Check All Folders */
        post: operations["imports_check_all_folders"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/folders/tree": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Folder Tree
         * @description The subfolders of one place in the location; without ``under`` those at its top.
         */
        get: operations["imports_get_folder_tree"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/model-drafts": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Create Model Draft */
        post: operations["imports_create_model_draft"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/model-drafts/{draft_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Model Draft */
        get: operations["imports_get_model_draft"];
        put?: never;
        post?: never;
        /**
         * Drop Model Draft
         * @description The form was closed: its files go.
         */
        delete: operations["imports_drop_model_draft"];
        options?: never;
        head?: never;
        /** Change Model Draft */
        patch: operations["imports_change_model_draft"];
        trace?: never;
    };
    "/api/v1/imports/model-drafts/{draft_id}/save": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Save Model Draft
         * @description 409 `outcome_changed` when saving would do something else than the page showed.
         */
        post: operations["imports_save_model_draft"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/models/{model_id}/plates": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Model Plates */
        get: operations["imports_list_model_plates"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/plates": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Create Manual Plate */
        post: operations["imports_create_manual_plate"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/plates/{plate_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Plate */
        get: operations["imports_get_plate"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/plates/{plate_id}/contents": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Replace Plate Contents */
        put: operations["imports_replace_plate_contents"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/plates/{plate_id}/estimates": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * List Estimates
         * @description Newest first, replaced ones included.
         */
        get: operations["imports_list_estimates"];
        put?: never;
        /** Add Manual Estimate */
        post: operations["imports_add_manual_estimate"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/plates/{plate_id}/figures": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * List Plate Figures
         * @description Every set of figures of the plate: the ones in use first, then the newest.
         */
        get: operations["imports_list_plate_figures"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/plates/{plate_id}/filament-names": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Set Filament Names
         * @description "Set colour" and "Set material": only the names change, the figures stay whose they are.
         */
        post: operations["imports_set_filament_names"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/plates/{plate_id}/project-answer": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Answer Project Question
         * @description "Which one is your project now?", for all plates that both files have.
         */
        post: operations["imports_answer_project_question"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/progress": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Progress
         * @description How far the files of the watched folder are that are being added. Null when none are.
         */
        get: operations["imports_get_progress"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/projects/{project_id}/parts": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /**
         * Link Project Parts
         * @description Links objects to parts after the import, for what is still unassigned.
         */
        put: operations["imports_link_project_parts"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/records": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * List Imports
         * @description Newest first.
         */
        get: operations["imports_list_imports"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/records/{record_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Import */
        get: operations["imports_get_import"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/records/{record_id}/belongs-to": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Answer Belongs To */
        post: operations["imports_answer_belongs_to"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/records/{record_id}/cancel": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Cancel Duplicate Import */
        post: operations["imports_cancel_duplicate_import"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/records/{record_id}/keep": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Keep Duplicate Import */
        post: operations["imports_keep_duplicate_import"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/records/{record_id}/parts": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Answer Parts */
        post: operations["imports_answer_parts"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/records/{record_id}/retry": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Retry Import */
        post: operations["imports_retry_import"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/records/{record_id}/revision": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Answer Revision */
        post: operations["imports_answer_revision"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/uploads": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Upload Files
         * @description Stores each file and queues its reading. One bad file does not stop the others.
         */
        post: operations["imports_upload_files"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/uploads/files": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Upload Import
         * @description One file of a drop. A refused one is an answer too, with ``turned_down`` and its reason.
         */
        post: operations["imports_upload_import"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/uploads/files/{import_id}/replacement": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Replace Import File
         * @description "Replace the file": the same import and address, and what was typed stays.
         */
        post: operations["imports_replace_import_file"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/uploads/files/{import_id}/sliced": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Upload Sliced File
         * @description "Add the .gcode" on a review: only a .gcode can be added here.
         */
        post: operations["imports_upload_sliced_file"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/uploads/model-drafts/{draft_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Upload To Model Draft
         * @description One file per request. A refused one is a 422 with the code of the reason.
         */
        post: operations["imports_upload_to_model_draft"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/watched": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Watched Folder */
        get: operations["imports_get_watched_folder"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/watched/missing": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * List Missing Watched Files
         * @description The files that aren't in their place any more, newest first, with where they can be now.
         */
        get: operations["imports_list_missing_watched_files"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/watched/missing/{file_id}/forget": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Forget Watched File
         * @description Only stops looking: the model and its copy of the file stay.
         */
        post: operations["imports_forget_watched_file"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/watched/missing/{file_id}/use-place": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Use New Watched Place */
        post: operations["imports_use_new_watched_place"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/watched/preview": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Preview Watched Folder */
        get: operations["imports_preview_watched_folder"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/watched/preview/accept": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Accept Watched Preview */
        post: operations["imports_accept_watched_preview"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/watched/scan": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Scan Watched Folder */
        post: operations["imports_scan_watched_folder"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/watched/subfolders/answer": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Answer Watched Subfolder
         * @description The answer about one share; 409 when that question isn't open any more.
         */
        post: operations["imports_answer_watched_subfolder"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/watched/trust-root": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Trust Watched Folder
         * @description Yes to one question about another disk; 409 when that question isn't open any more.
         */
        post: operations["imports_trust_watched_folder"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/inbox": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Inbox
         * @description ``from`` and ``to`` are local days, both included, and win over ``when``.
         */
        get: operations["inbox_get_inbox"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/inbox/{alert_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Inbox Alert */
        get: operations["inbox_get_inbox_alert"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/inbox/watched": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Watched
         * @description The side column of the inbox.
         */
        get: operations["inbox_get_watched"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/bulk/collections": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Bulk Collections */
        post: operations["library_bulk_collections"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/bulk/favourites": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Bulk Favourites */
        post: operations["library_bulk_favourites"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/bulk/tags": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Bulk Tags */
        post: operations["library_bulk_tags"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/choices": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Choices
         * @description Every choice of the filters, with what it would leave of the list.
         */
        get: operations["library_get_choices"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/collections": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * List Collections
         * @description A to Z.
         */
        get: operations["library_list_collections"];
        put?: never;
        /** Create Collection */
        post: operations["library_create_collection"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/collections/{collection_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        /** Delete Collection */
        delete: operations["library_delete_collection"];
        options?: never;
        head?: never;
        /** Rename Collection */
        patch: operations["library_rename_collection"];
        trace?: never;
    };
    "/api/v1/library/collections/{collection_id}/merge": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Merge Collections */
        post: operations["library_merge_collections"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/collections/{collection_id}/opened": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Mark Collection Opened
         * @description For the collections used last. Looking is not history.
         */
        post: operations["library_mark_collection_opened"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/counts": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Counts
         * @description The numbers of the contents list.
         */
        get: operations["library_get_counts"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/facets": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Facets
         * @deprecated
         * @description See ``old_answers.py``.
         */
        get: operations["library_get_facets"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/files/{model_file_id}/download": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Download File */
        get: operations["library_download_file"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/files/{model_file_id}/picture": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Picture
         * @description A JPG, PNG or WebP of the model, drawn anew. Any other file is a 404.
         */
        get: operations["library_get_picture"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/files/{stored_file_id}/preview": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Preview
         * @description The 3D view. `full` has every triangle; a 404 `preview_not_ready` says since when it is being
         *     made.
         */
        get: operations["library_get_preview"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/files/{stored_file_id}/thumbnail": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Thumbnail */
        get: operations["library_get_thumbnail"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/links/check": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Check Link
         * @description Whether a link is already saved, also when it is written a bit differently.
         */
        get: operations["library_check_link"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/links/for-file": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Links For File
         * @description Saved links without files that an uploaded file name probably belongs to.
         */
        get: operations["library_links_for_file"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/models": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Models */
        get: operations["library_list_models"];
        put?: never;
        /** Create Model */
        post: operations["library_create_model"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/models/{model_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Model */
        get: operations["library_get_model"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        /** Update Model */
        patch: operations["library_update_model"];
        trace?: never;
    };
    "/api/v1/library/models/{model_id}/details": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /**
         * Save Details
         * @description The form "Edit". Changed elsewhere meanwhile: 409 with the present values in ``context``.
         */
        put: operations["library_save_details"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/models/{model_id}/download": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Download Model Files
         * @description The files of a model as one zip: all of them, or the chosen ones.
         */
        get: operations["library_download_model_files"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/models/{model_id}/favourite": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Set Favourite */
        put: operations["library_set_favourite"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/models/{model_id}/opened": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Mark Opened */
        post: operations["library_mark_opened"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/models/{model_id}/own-tags": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /**
         * Set Own Tags Only
         * @description "Keep my own tags", or allow suggestions again.
         */
        put: operations["library_set_own_tags_only"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/models/{model_id}/parts": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Add Part */
        post: operations["library_add_part"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/models/{model_id}/parts/order": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Reorder Parts */
        put: operations["library_reorder_parts"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/models/{model_id}/related/{other_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /**
         * Answer Related
         * @description "Link the two" or "Not related". It is asked once per pair.
         */
        put: operations["library_answer_related"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/models/{model_id}/size": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /**
         * Set Model Size
         * @description The size of a model that has no revision yet.
         */
        put: operations["library_set_model_size"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/models/{model_id}/sources": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Add Source */
        post: operations["library_add_source"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/models/{model_id}/tags": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Add Tag */
        post: operations["library_add_tag"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/models/{model_id}/tags/keep": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Keep Tag
         * @description "Keep as mine", for a tag that AI added.
         */
        post: operations["library_keep_tag"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/models/{model_id}/tags/lock": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Set Tag Lock */
        put: operations["library_set_tag_lock"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/models/{model_id}/tags/remove": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Remove Tag */
        post: operations["library_remove_tag"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/name-offer": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Name Offer
         * @description Words to offer as another name of the model that was just opened, if there are any.
         */
        get: operations["library_get_name_offer"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/name-offer/decline": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Decline Name Offer */
        post: operations["library_decline_name_offer"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/near-misses": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Near Misses
         * @description What to offer when this search or these filters find nothing.
         */
        get: operations["library_get_near_misses"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/other-names": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * List Other Names
         * @description By model, then A to Z. Those of archived models are left out.
         */
        get: operations["library_list_other_names"];
        put?: never;
        /** Add Other Name */
        post: operations["library_add_other_name"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/other-names/{name_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        /** Delete Other Name */
        delete: operations["library_delete_other_name"];
        options?: never;
        head?: never;
        /** Rename Other Name */
        patch: operations["library_rename_other_name"];
        trace?: never;
    };
    "/api/v1/library/other-names/{name_id}/merge": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Merge Other Names
         * @description Only into another name of the same model.
         */
        post: operations["library_merge_other_names"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/parts/{part_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        /** Update Part */
        patch: operations["library_update_part"];
        trace?: never;
    };
    "/api/v1/library/parts/{part_id}/merge": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Merge Parts */
        post: operations["library_merge_parts"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/parts/{part_id}/revisions": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Add Revision */
        post: operations["library_add_revision"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/parts/{part_id}/split": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Split Part */
        post: operations["library_split_part"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/recent-searches": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * List Recent Searches
         * @description The last 8 different searches, newest first.
         */
        get: operations["library_list_recent_searches"];
        put?: never;
        /**
         * Record Search
         * @description For a search that was started with Enter or by choosing a row, not while typing.
         */
        post: operations["library_record_search"];
        /** Clear Recent Searches */
        delete: operations["library_clear_recent_searches"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/revisions/{revision_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        /** Update Revision */
        patch: operations["library_update_revision"];
        trace?: never;
    };
    "/api/v1/library/revisions/{revision_id}/compare/{other_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Compare Revisions */
        get: operations["library_compare_revisions"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/revisions/{revision_id}/fit": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /**
         * Save Fit
         * @description "Did it fit?": the whole form in one save.
         */
        put: operations["library_save_fit"];
        /** Record Fit */
        post: operations["library_record_fit"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/revisions/{revision_id}/preferred": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Set Preferred */
        put: operations["library_set_preferred"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/revisions/{revision_id}/unit": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Set Unit */
        put: operations["library_set_unit"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/saved-searches": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * List Saved Searches
         * @description A to Z.
         */
        get: operations["library_list_saved_searches"];
        put?: never;
        /**
         * Create Saved Search
         * @description A name that is used is refused with ``name_taken``; the context has its ID and version.
         */
        post: operations["library_create_saved_search"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/saved-searches/{search_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Update Saved Search */
        put: operations["library_update_saved_search"];
        post?: never;
        /** Delete Saved Search */
        delete: operations["library_delete_saved_search"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/sources/{source_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Update Source */
        put: operations["library_update_source"];
        post?: never;
        /** Remove Source */
        delete: operations["library_remove_source"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/sources/{source_id}/working": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /**
         * Mark Source
         * @description The owner says whether the address still works; the app never opens it.
         */
        put: operations["library_mark_source"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/suggestions": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Suggestions */
        get: operations["library_get_suggestions"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/tag-proposals/{proposal_id}/decision": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Decide Tag */
        post: operations["library_decide_tag"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/tags": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Tags */
        get: operations["library_list_tags"];
        put?: never;
        /** Create Tag */
        post: operations["library_create_tag"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/tags/{tag_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        /**
         * Delete Tag
         * @description Takes the tag off every model. The models stay.
         */
        delete: operations["library_delete_tag"];
        options?: never;
        head?: never;
        /** Rename Tag */
        patch: operations["library_rename_tag"];
        trace?: never;
    };
    "/api/v1/library/tags/{tag_id}/merge": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Merge Tags */
        post: operations["library_merge_tags"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/undo": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Undo Several
         * @description Undoes every try of one action at once, completely or not at all.
         */
        post: operations["library_undo_several"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/library/undo/{event_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Undo
         * @description Undoes one entry of the library, or an undo. The answer has the new entry, to put it back.
         *
         *     Refused as a whole when it would archive a model that can't be archived now.
         */
        post: operations["library_undo"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/planner/dates": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * List Dates
         * @description Without the past ones, sorted by start.
         */
        get: operations["planner_list_dates"];
        put?: never;
        /** Add Dates */
        post: operations["planner_add_dates"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/planner/dates/{date_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Change Dates */
        put: operations["planner_change_dates"];
        post?: never;
        /** Remove Dates */
        delete: operations["planner_remove_dates"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/planner/items": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * List Items
         * @description The open projects, newest first.
         */
        get: operations["planner_list_items"];
        put?: never;
        /**
         * Add Item
         * @description Adds one item. Nothing is reserved. A 409 has one of the codes of ``ItemRefusal``.
         */
        post: operations["planner_add_item"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/planner/items/{project_id}/remove": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Remove Item
         * @description Takes the whole item off the list, while none of its prints started or has filament.
         */
        post: operations["planner_remove_item"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/planner/settings": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Settings */
        get: operations["planner_get_settings"];
        /** Update Settings */
        put: operations["planner_update_settings"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/planner/undo/{event_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Preview Undo
         * @description What undoing the entry would do, or why it can't be. Changes nothing.
         */
        get: operations["planner_preview_undo"];
        put?: never;
        /**
         * Undo
         * @description Undoes a save of the planner, or an undo. The answer has the new entry, to put it back.
         */
        post: operations["planner_undo"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/printer/attempts": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Attempts */
        get: operations["printer_list_attempts"];
        put?: never;
        /** Log Attempt */
        post: operations["printer_log_attempt"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/printer/attempts/{attempt_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Attempt */
        get: operations["printer_get_attempt"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/printer/attempts/{attempt_id}/camera-picture": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Kept Picture
         * @description The last camera picture of this print.
         */
        get: operations["printer_get_kept_picture"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/printer/attempts/{attempt_id}/candidates": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * List Model Candidates
         * @description Which models this print may be of. ``model_id``: only that one, which the owner looked up.
         */
        get: operations["printer_list_model_candidates"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/printer/attempts/{attempt_id}/confirm": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Confirm Attempt */
        post: operations["printer_confirm_attempt"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/printer/attempts/{attempt_id}/confirm/preview": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Preview Confirm */
        post: operations["printer_preview_confirm"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/printer/attempts/{attempt_id}/contents": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Edit Attempt Contents */
        put: operations["printer_edit_attempt_contents"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/printer/attempts/{attempt_id}/folded": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Fold Form */
        put: operations["printer_fold_form"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/printer/attempts/{attempt_id}/form": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Result Form */
        get: operations["printer_get_result_form"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/printer/attempts/{attempt_id}/match": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Match Attempt */
        put: operations["printer_match_attempt"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/printer/attempts/{attempt_id}/match/undo": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Undo Match */
        post: operations["printer_undo_match"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/printer/attempts/{attempt_id}/merge": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Merge Attempts */
        post: operations["printer_merge_attempts"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/printer/attempts/{attempt_id}/not-the-same": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Keep Apart
         * @description "They're two prints", or "It's a new print".
         */
        post: operations["printer_keep_apart"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/printer/attempts/{attempt_id}/photo": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Attempt Photo */
        get: operations["printer_get_attempt_photo"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/printer/attempts/{attempt_id}/put-back": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Put Print Back */
        post: operations["printer_put_print_back"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/printer/attempts/{attempt_id}/remove": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Remove Print */
        post: operations["printer_remove_print"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/printer/attempts/{attempt_id}/timeline": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Timeline
         * @description What happened between the start and the end, in order. Both ends stand with the print.
         */
        get: operations["printer_get_timeline"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/printer/attempts/accept-estimates": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Accept Estimates */
        post: operations["printer_accept_estimates"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/printer/attempts/draft-form": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Get Draft Form
         * @description The form for a print that is being logged. Writes nothing.
         */
        post: operations["printer_get_draft_form"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/printer/attempts/preview": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Preview Log */
        post: operations["printer_preview_log"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/printer/attempts/to-confirm": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Prints To Confirm */
        get: operations["printer_list_prints_to_confirm"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/printer/demo-state": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Demo State */
        get: operations["printer_get_demo_state"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/printer/page": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Page
         * @description Asking for it says that somebody looks, so a picture comes every few seconds.
         */
        get: operations["printer_get_page"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/printer/printers": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Printers */
        get: operations["printer_list_printers"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/printer/printers/{printer_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Printer */
        get: operations["printer_get_printer"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/printer/printers/{printer_id}/camera/frame": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Camera Frame */
        get: operations["printer_get_camera_frame"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/printer/printers/{printer_id}/connection": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Connection */
        get: operations["printer_get_connection"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/printer/printers/{printer_id}/diagnostic-file": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Diagnostic File */
        get: operations["printer_get_diagnostic_file"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/printer/printers/{printer_id}/look-now": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Look Now
         * @description "Try now": one look of the app beside its planned ones.
         */
        post: operations["printer_look_now"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/printer/printers/{printer_id}/monitoring": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Set Monitoring */
        put: operations["printer_set_monitoring"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/printer/printers/{printer_id}/observations": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Observations */
        get: operations["printer_list_observations"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/printer/prints": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Prints */
        get: operations["printer_list_prints"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/printer/prints/{attempt_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Print */
        get: operations["printer_get_print"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/printer/status": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Status
         * @description The printer status in the header of every page. Null when no printer is set up.
         */
        get: operations["printer_get_status"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/printer/undo": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Undo Change
         * @description Takes back everything that one change did, for every print it was about or for none.
         */
        post: operations["printer_undo_change"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/printer/uploads/attempts/{attempt_id}/photo": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Add Attempt Photo */
        put: operations["printer_add_attempt_photo"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/printer/uploads/print-photos": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Upload Print Photo
         * @description Saving the form attaches it.
         */
        post: operations["printer_upload_print_photo"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/printer/uploads/print-photos/{photo_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        /** Discard Print Photo */
        delete: operations["printer_discard_print_photo"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/spools": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Spools */
        get: operations["spools_list_spools"];
        put?: never;
        /** Add Spool */
        post: operations["spools_add_spool"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/spools/{spool_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Spool */
        get: operations["spools_get_spool"];
        /** Update Spool */
        put: operations["spools_update_spool"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/spools/{spool_id}/adjustments": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Adjust Spool
         * @description Filament added or thrown away, with an optional note.
         */
        post: operations["spools_adjust_spool"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/spools/{spool_id}/balance": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Explain Balance
         * @description Why the spool has this number.
         */
        get: operations["spools_explain_balance"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/spools/{spool_id}/ledger": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Ledger */
        get: operations["spools_list_ledger"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/spools/{spool_id}/tare": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Correct Tare */
        put: operations["spools_correct_tare"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/spools/{spool_id}/tare/preview": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Preview Tare
         * @description Which earlier readings a corrected empty weight would restate. Stores nothing.
         */
        post: operations["spools_preview_tare"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/spools/attempts/{attempt_id}/usage": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Attempt Usage */
        get: operations["spools_get_attempt_usage"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/spools/settings": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Settings */
        get: operations["spools_get_settings"];
        /** Update Settings */
        put: operations["spools_update_settings"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/spools/slots": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * List Slots
         * @description What the owner says is loaded, now or at an earlier moment.
         */
        get: operations["spools_list_slots"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/storage": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Storage */
        get: operations["storage_get_storage"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/storage/cache/clear": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Clear Cache */
        post: operations["storage_clear_cache"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/storage/health": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Health */
        get: operations["storage_get_health"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/storage/health/check": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Check Health Now
         * @description "Check now". Busy for 15 s at most; what gave no answer by then says so.
         */
        post: operations["storage_check_health_now"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/storage/previews/clear": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Clear Previews */
        post: operations["storage_clear_previews"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/storage/state": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Disk State
         * @description For the bars on every page. Asked every 30 s, so it counts nothing.
         */
        get: operations["storage_get_disk_state"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/system/info": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Info */
        get: operations["system_info"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/system/saves/{key}/outcome": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Look Up Save Outcome
         * @description For a page whose save got no answer. A POST, because it closes a key that saved nothing.
         */
        post: operations["system_look_up_save_outcome"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/health/live": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Live */
        get: operations["health_live"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/health/ready": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Ready */
        get: operations["health_ready"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
}
export type webhooks = Record<string, never>;
export interface components {
    schemas: {
        /**
         * AbilityState
         * @description Whether the printer gives something. An old value counts as unavailable now.
         * @enum {string}
         */
        AbilityState: "supported" | "unavailable_now" | "not_tested" | "not_supported" | "no_permission";
        /** AcceptChangeRequest */
        AcceptChangeRequest: {
            /** Collection Id */
            collection_id?: string | null;
            /** Model Ids */
            model_ids: string[];
            /** Name */
            name: string | null;
        };
        /**
         * AcceptedPrint
         * @description One print of the list that the owner saw.
         */
        AcceptedPrint: {
            /**
             * Attempt Id
             * Format: uuid
             */
            attempt_id: string;
            /** Basis */
            basis: string;
            /** Version */
            version: number;
        };
        /** AcceptedTagPart */
        AcceptedTagPart: {
            /** Text */
            text: string;
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            type: "accepted_tag";
        };
        /** AcceptEstimatesRequest */
        AcceptEstimatesRequest: {
            /** Prints */
            prints: components["schemas"]["AcceptedPrint"][];
        };
        /** AcceptEstimatesResult */
        AcceptEstimatesResult: {
            /** Accepted */
            accepted: string[];
            /** Skipped */
            skipped: components["schemas"]["SkippedAttempt"][];
            /** Undo Id */
            undo_id?: string | null;
        };
        /** AcceptPreviewIn */
        AcceptPreviewIn: {
            /** Groups */
            groups?: components["schemas"]["GroupModel"][] | null;
        };
        /** AcceptPreviewOut */
        AcceptPreviewOut: {
            /** Accepted Files */
            accepted_files: number;
        };
        /** AcceptRequest */
        AcceptRequest: {
            library_filter?: components["schemas"]["LibraryFilter"] | null;
            plate_filter?: components["schemas"]["PlateFilter"] | null;
            /** Value */
            value?: string | null;
        };
        /** ActivityChoices */
        ActivityChoices: {
            /** Actor Types */
            actor_types: components["schemas"]["ActorCount"][];
        };
        /** ActivityDayOut */
        ActivityDayOut: {
            /**
             * Day
             * Format: date
             */
            day: string;
            /** Groups */
            groups: components["schemas"]["ActivityGroupOut"][];
        };
        /** ActivityDaysOut */
        ActivityDaysOut: {
            /** Days */
            days: components["schemas"]["ActivityDayOut"][];
            /** Older */
            older: string | null;
            totals: components["schemas"]["ActivityTotalsOut"];
        };
        /** ActivityEventDetail */
        ActivityEventDetail: {
            event: components["schemas"]["ActivityEventOut"];
            /** Related */
            related: components["schemas"]["ActivityEventOut"][];
            /** Related Total */
            related_total: number;
        };
        /** ActivityEventOut */
        ActivityEventOut: {
            /** Action */
            action: string;
            /** Actor Name */
            actor_name: string;
            actor_type: components["schemas"]["ActorType"];
            /** Ai */
            ai: {
                [key: string]: unknown;
            } | null;
            /** Changes */
            changes: {
                [key: string]: unknown;
            };
            /** Corrected By Event Id */
            corrected_by_event_id: string | null;
            corrected_count: components["schemas"]["CorrectedCountOut"] | null;
            /** Corrects Event Id */
            corrects_event_id: string | null;
            /** Correlation Id */
            correlation_id: string | null;
            /** Detail */
            detail: (components["schemas"]["TextPart"] | components["schemas"]["LinkPart"] | components["schemas"]["NamePart"] | components["schemas"]["SuggestedTagPart"] | components["schemas"]["AcceptedTagPart"])[];
            /** Facts */
            facts: {
                [key: string]: unknown;
            };
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Is Waiting */
            is_waiting: boolean;
            /** Items */
            items: components["schemas"]["LinkedItemOut"][];
            /**
             * Occurred At
             * Format: date-time
             */
            occurred_at: string;
            outcome: components["schemas"]["ActivityOutcome"];
            /**
             * Recorded At
             * Format: date-time
             */
            recorded_at: string;
            result: components["schemas"]["ActivityResult"];
            /** Sample */
            sample: boolean;
            /** Sentence */
            sentence: (components["schemas"]["TextPart"] | components["schemas"]["LinkPart"] | components["schemas"]["NamePart"] | components["schemas"]["SuggestedTagPart"] | components["schemas"]["AcceptedTagPart"])[];
            /** Source */
            source: string | null;
            /** Summary */
            summary: string;
            /** Target Id */
            target_id: string | null;
            /** Target Label */
            target_label: string | null;
            /** Target Type */
            target_type: string;
            topic: components["schemas"]["ActivityTopic"];
            undo: components["schemas"]["UndoStateOut"];
            /** Undoes Event Id */
            undoes_event_id: string | null;
        };
        /**
         * ActivityGroupOut
         * @description What followed from one request. A single entry is a group of one step.
         */
        ActivityGroupOut: {
            /** Correlation Id */
            correlation_id: string | null;
            /**
             * Occurred At
             * Format: date-time
             */
            occurred_at: string;
            /** Sample */
            sample: boolean;
            /** Step Count */
            step_count: number;
            /** Steps */
            steps: components["schemas"]["ActivityEventOut"][];
        };
        /**
         * ActivityOutcome
         * @enum {string}
         */
        ActivityOutcome: "succeeded" | "failed" | "cancelled" | "proposed" | "rejected" | "seen";
        /**
         * ActivityResult
         * @description How an entry reads now: its outcome, unless a newer entry undid or corrected it.
         * @enum {string}
         */
        ActivityResult: "succeeded" | "failed" | "cancelled" | "proposed" | "rejected" | "seen" | "corrected" | "undone";
        /**
         * ActivityTopic
         * @description What an entry is about, worked out from its action and target (``activity/topics.py``).
         * @enum {string}
         */
        ActivityTopic: "models" | "filament" | "plans" | "prints" | "alerts" | "settings";
        /**
         * ActivityTotalsOut
         * @description For the current filters; a group counts as one.
         */
        ActivityTotalsOut: {
            /** Newest Recorded At */
            newest_recorded_at: string | null;
            /** Oldest At */
            oldest_at: string | null;
            /** Sample Total */
            sample_total: number;
            /** Total */
            total: number;
        };
        /** ActorCount */
        ActorCount: {
            actor_type: components["schemas"]["ActorType"];
            /** Count */
            count: number;
        };
        /**
         * ActorType
         * @enum {string}
         */
        ActorType: "owner" | "app" | "connector" | "ai";
        /** AddedOut */
        AddedOut: {
            /**
             * Model Id
             * Format: uuid
             */
            model_id: string;
            /** Revision Ids */
            revision_ids: string[];
            /** Undo Until */
            undo_until: string | null;
        };
        /** AddedPictures */
        AddedPictures: {
            /** Added */
            added: number;
            /** Already There */
            already_there: number;
            /** Picture Ids */
            picture_ids: string[];
            /** Skipped */
            skipped: components["schemas"]["SkippedPictures"][];
        };
        /** AddIn */
        AddIn: {
            /** Outcome Key */
            outcome_key: string;
            /** Version */
            version: number;
        };
        /**
         * AddOutcome
         * @enum {string}
         */
        AddOutcome: "added" | "already_there" | "skipped";
        /**
         * AddSpoolRequest
         * @description Without a reading the amount is unknown. ``tare_g`` saves an empty weight without one.
         *
         *     ``tare_copied_from`` names the similar spool whose empty weight was taken over: a guess.
         */
        AddSpoolRequest: {
            /** Bought Net G */
            bought_net_g?: string | null;
            /** Brand */
            brand?: string | null;
            /** Colour Hex */
            colour_hex?: string | null;
            /** Colour Name */
            colour_name?: string | null;
            /** Family */
            family?: string | null;
            /** Finish */
            finish?: string | null;
            /** Label */
            label: string;
            /** Lot */
            lot?: string | null;
            /** Material */
            material: string;
            /** Notes */
            notes?: string | null;
            /** Price */
            price?: string | null;
            reading?: components["schemas"]["ReadingRequest"] | null;
            /** Tare Copied From */
            tare_copied_from?: string | null;
            /** Tare G */
            tare_g?: string | null;
        };
        /**
         * AdjustedSpool
         * @description The spool after filament was added or thrown away, with the entry that Undo takes back.
         */
        AdjustedSpool: {
            amount_state: components["schemas"]["AmountState"];
            /** Available G */
            available_g: string | null;
            /** Bought Net G */
            bought_net_g: string | null;
            /** Brand */
            brand: string | null;
            /** Code */
            code: string;
            /** Colour Hex */
            colour_hex: string | null;
            /** Colour Name */
            colour_name: string | null;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /**
             * Estimated Since G
             * Format: decimal
             * @example 12.5
             */
            estimated_since_g: string;
            /**
             * Event Id
             * Format: uuid
             */
            event_id: string;
            /** Expected Leftover G */
            expected_leftover_g: string | null;
            /** Family */
            family: string | null;
            /** Finish */
            finish: string | null;
            /** Gross G */
            gross_g: string | null;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Is Upper Bound */
            is_upper_bound: boolean;
            /** Label */
            label: string;
            /** Label Printed At */
            label_printed_at: string | null;
            /** Lot */
            lot: string | null;
            /** Material */
            material: string;
            /** Measured At */
            measured_at: string | null;
            /** Net G */
            net_g: string | null;
            /** Notes */
            notes: string | null;
            /** Over Reserved G */
            over_reserved_g: string | null;
            /** Price */
            price: string | null;
            /** Prints Miss Waste */
            prints_miss_waste: boolean;
            /**
             * Reserved G
             * Format: decimal
             * @example 12.5
             */
            reserved_g: string;
            /** Retired At */
            retired_at: string | null;
            /** Saved Tare G */
            saved_tare_g: string | null;
            /** Simulated */
            simulated: boolean;
            /** Stock Revision */
            stock_revision: number;
            /** Tare Copied From */
            tare_copied_from: string | null;
            /** Tare G */
            tare_g: string | null;
            /** Tare Is Guess */
            tare_is_guess: boolean;
            /** Version */
            version: number;
            /**
             * Weighed Holds G
             * Format: decimal
             * @example 12.5
             */
            weighed_holds_g: string;
        };
        /**
         * AdjustmentRequest
         * @description ``grams`` is what was added or thrown away. A wrong number is corrected by weighing the spool
         *     or typing what is left (``filament``).
         */
        AdjustmentRequest: {
            /**
             * Grams
             * Format: decimal
             * @example 12.5
             */
            grams: string;
            kind: components["schemas"]["EntryKind"];
            /** Occurred At */
            occurred_at?: string | null;
            /**
             * Reason
             * @default
             */
            reason: string;
        };
        /**
         * AiBlock
         * @description Why a part can't work now, whatever its switch says.
         * @enum {string}
         */
        AiBlock: "ai_off" | "not_set_up" | "no_answer" | "not_allowed" | "test_failed" | "no_picture_model" | "sample_only";
        /**
         * AiNode
         * @description Never its address. Names of models are None when they aren't set up.
         */
        AiNode: {
            /** Checked At */
            checked_at: string | null;
            /** Embedding Model */
            embedding_model: string | null;
            /** Name */
            name: string;
            /** Picture Model */
            picture_model: string | null;
            state: components["schemas"]["AiState"];
            /** State Since */
            state_since: string | null;
            test: components["schemas"]["ConnectionTest"] | null;
            /** Text Model */
            text_model: string | null;
        };
        /**
         * AiPart
         * @description What can be on or off, and can work or not.
         * @enum {string}
         */
        AiPart: "answers" | "tags" | "descriptions" | "meaning" | "detection";
        /** AiPartState */
        AiPartState: {
            blocked_by: components["schemas"]["AiBlock"] | null;
            /** Is On */
            is_on: boolean;
            part: components["schemas"]["AiPart"];
        };
        /** AiSettingsPage */
        AiSettingsPage: {
            /** Accept Ai Tags */
            accept_ai_tags: boolean;
            /** Ai On */
            ai_on: boolean;
            /** Answers On */
            answers_on: boolean;
            /** Background Expiry S */
            background_expiry_s: number;
            /** Descriptions On */
            descriptions_on: boolean;
            /** Has Sample Ai */
            has_sample_ai: boolean;
            /** Meaning On */
            meaning_on: boolean;
            node: components["schemas"]["AiNode"];
            /** Parts */
            parts: components["schemas"]["AiPartState"][];
            /** Queue Limit */
            queue_limit: number;
            /** Run Timeout S */
            run_timeout_s: number;
            /** Sample Ai On */
            sample_ai_on: boolean;
            /** Tags For New Models */
            tags_for_new_models: boolean;
            /** Tags On */
            tags_on: boolean;
            /** Version */
            version: number;
        };
        /** AiSettingsSaved */
        AiSettingsSaved: {
            /** Cancelled Run Ids */
            cancelled_run_ids: string[];
            /** Cancelled Runs */
            cancelled_runs: number;
            /** Event Id */
            event_id: string | null;
            settings: components["schemas"]["AiSettingsPage"];
        };
        /** AiSettingsUpdate */
        AiSettingsUpdate: {
            /** Accept Ai Tags */
            accept_ai_tags: boolean;
            /** Ai On */
            ai_on: boolean;
            /** Answers On */
            answers_on: boolean;
            /** Background Expiry S */
            background_expiry_s: number;
            /** Descriptions On */
            descriptions_on: boolean;
            /** Meaning On */
            meaning_on: boolean;
            /** Queue Limit */
            queue_limit: number;
            /** Run Timeout S */
            run_timeout_s: number;
            /** Sample Ai On */
            sample_ai_on: boolean;
            /** Tags For New Models */
            tags_for_new_models: boolean;
            /** Tags On */
            tags_on: boolean;
            /** Version */
            version: number;
        };
        /**
         * AiState
         * @description Asleep or unreachable is a different fact from switched off.
         * @enum {string}
         */
        AiState: "ready" | "unknown" | "unreachable" | "refused" | "not_configured" | "switched_off";
        /**
         * AlertAnswer
         * @enum {string}
         */
        AlertAnswer: "confirmed" | "dismissed";
        /**
         * AlertCategory
         * @enum {string}
         */
        AlertCategory: "visual_failure" | "printer_failure" | "needs_attention" | "camera_interrupted" | "telemetry_interrupted" | "temperature" | "finish_shifted" | "low_stock" | "print_finished" | "print_ended_unknown" | "print_cancelled" | "visit_moved" | "folder_out_of_reach";
        /** AlertDetail */
        AlertDetail: {
            answer: components["schemas"]["AlertAnswer"] | null;
            /** Attempt Id */
            attempt_id: string | null;
            /** Back Since */
            back_since: string | null;
            category: components["schemas"]["AlertCategory"];
            closed_by: components["schemas"]["ClosedBy"] | null;
            /** Detail */
            detail: string;
            /** Evidence */
            evidence: {
                [key: string]: unknown;
            };
            /** Finding Count */
            finding_count: number;
            /** Findings */
            findings: components["schemas"]["AlertFinding"][];
            /**
             * First Observed At
             * Format: date-time
             */
            first_observed_at: string;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Is Demo */
            is_demo: boolean;
            /** Is Muted */
            is_muted: boolean;
            /** Is New */
            is_new: boolean;
            kind: components["schemas"]["AlertKind"];
            /**
             * Last Observed At
             * Format: date-time
             */
            last_observed_at: string;
            /**
             * New Since
             * Format: date-time
             */
            new_since: string;
            /** Period Count */
            period_count: number;
            /** Periods */
            periods: components["schemas"]["AlertPeriod"][];
            /** Printer Id */
            printer_id: string | null;
            /** Resolved At */
            resolved_at: string | null;
            severity: components["schemas"]["Severity"];
            /** Simulated */
            simulated: boolean;
            /**
             * Started At
             * Format: date-time
             */
            started_at: string;
            state: components["schemas"]["AlertState"];
            /** Title */
            title: string;
        };
        /** AlertFinding */
        AlertFinding: {
            /** Detail */
            detail: string;
            /** Evidence */
            evidence: {
                [key: string]: unknown;
            };
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /**
             * Observed At
             * Format: date-time
             */
            observed_at: string;
        };
        /**
         * AlertKind
         * @description What the owner filters and mutes. Several categories can share a kind.
         * @enum {string}
         */
        AlertKind: "possible_problem" | "printer_failure" | "needs_attention" | "temperature" | "camera" | "status" | "hours" | "filament" | "ended" | "folders";
        /** AlertList */
        AlertList: {
            /**
             * As Of
             * Format: date-time
             */
            as_of: string;
            /** Items */
            items: components["schemas"]["AlertView"][];
            /** Kind Counts */
            kind_counts: components["schemas"]["KindCount"][];
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
            /** Total */
            total: number;
        };
        /** AlertPeriod */
        AlertPeriod: {
            /** Ended At */
            ended_at: string | null;
            /**
             * Started At
             * Format: date-time
             */
            started_at: string;
        };
        /**
         * AlertPictureOrigin
         * @description Where a picture came from. It stays with the picture, whatever the source is later.
         * @enum {string}
         */
        AlertPictureOrigin: "own_printer" | "recording";
        /**
         * AlertState
         * @enum {string}
         */
        AlertState: "open" | "back" | "closed";
        /** AlertSummary */
        AlertSummary: {
            /** Failures While Muted */
            failures_while_muted: number;
            /** New Count */
            new_count: number;
        };
        /** AlertView */
        AlertView: {
            answer: components["schemas"]["AlertAnswer"] | null;
            /** Attempt Id */
            attempt_id: string | null;
            /** Back Since */
            back_since: string | null;
            category: components["schemas"]["AlertCategory"];
            closed_by: components["schemas"]["ClosedBy"] | null;
            /** Detail */
            detail: string;
            /** Evidence */
            evidence: {
                [key: string]: unknown;
            };
            /**
             * First Observed At
             * Format: date-time
             */
            first_observed_at: string;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Is Demo */
            is_demo: boolean;
            /** Is Muted */
            is_muted: boolean;
            /** Is New */
            is_new: boolean;
            kind: components["schemas"]["AlertKind"];
            /**
             * Last Observed At
             * Format: date-time
             */
            last_observed_at: string;
            /**
             * New Since
             * Format: date-time
             */
            new_since: string;
            /** Period Count */
            period_count: number;
            /** Printer Id */
            printer_id: string | null;
            /** Resolved At */
            resolved_at: string | null;
            severity: components["schemas"]["Severity"];
            /** Simulated */
            simulated: boolean;
            /**
             * Started At
             * Format: date-time
             */
            started_at: string;
            state: components["schemas"]["AlertState"];
            /** Title */
            title: string;
        };
        /** AllowAgainRequest */
        AllowAgainRequest: {
            /** Suggestion Ids */
            suggestion_ids: string[];
        };
        /** AllowedAgain */
        AllowedAgain: {
            /** Allowed */
            allowed: number;
        };
        /** AllSeenRequest */
        AllSeenRequest: {
            /**
             * As Of
             * Format: date-time
             */
            as_of: string;
        };
        /** AllSeenResult */
        AllSeenResult: {
            /** Changed */
            changed: number;
        };
        /**
         * AmountCertainty
         * @description How the amount is known. The first that applies, in this order.
         * @enum {string}
         */
        AmountCertainty: "unknown" | "probably_empty" | "at_most" | "rough" | "old_reading" | "estimated" | "measured";
        /**
         * AmountOut
         * @description Unrounded. ``free_g`` is for the owner; a new plate can only use ``new_plates_g``.
         *
         *     ``free_g`` null on a known amount: ``free_unknown_until`` says when it can be told.
         *     ``short_g`` above 0: that much too little for what is reserved.
         */
        AmountOut: {
            /** Amount Misses Waste */
            amount_misses_waste: boolean;
            certainty: components["schemas"]["AmountCertainty"];
            /**
             * Estimated Since G
             * Format: decimal
             * @example 12.5
             */
            estimated_since_g: string;
            /** Estimated Use G */
            estimated_use_g: string | null;
            /** Expected Left G */
            expected_left_g: string | null;
            /** Extra Held G */
            extra_held_g: string | null;
            /** Free G */
            free_g: string | null;
            free_unknown_until: components["schemas"]["FreeUnknownUntil"] | null;
            /** Is Upper Bound */
            is_upper_bound: boolean;
            /**
             * Listed G
             * Format: decimal
             * @example 12.5
             */
            listed_g: string;
            /** Net G */
            net_g: string | null;
            /** New Plates G */
            new_plates_g: string | null;
            /** Prints Miss Waste */
            prints_miss_waste: boolean;
            /**
             * Reserved G
             * Format: decimal
             * @example 12.5
             */
            reserved_g: string;
            /** Reserved Misses Waste */
            reserved_misses_waste: boolean;
            /** Short G */
            short_g: string | null;
            /** Short Is At Least */
            short_is_at_least: boolean;
            /** Uncounted Weighing Is Reason */
            uncounted_weighing_is_reason: boolean;
        };
        /**
         * AmountPreview
         * @description What a change would do to one spool. Stores nothing.
         */
        AmountPreview: {
            after: components["schemas"]["AmountOut"];
            before: components["schemas"]["AmountOut"];
        };
        /**
         * AmountState
         * @description How the remaining amount is known, worst first (D4, "States of an amount").
         *
         *     The same values as ``free_filament_types.AmountCertainty``. ``unknown`` spools stay out of
         *     plans and are named.
         * @enum {string}
         */
        AmountState: "unknown" | "probably_empty" | "at_most" | "rough" | "old_reading" | "estimated" | "measured";
        /** Answer */
        Answer: {
            /**
             * Comparisons
             * @default []
             */
            comparisons: components["schemas"]["filamentry__ai__answers__Comparison"][];
            /**
             * Gaps
             * @default []
             */
            gaps: string[];
            /** Intent */
            intent: string;
            library_filter?: components["schemas"]["LibraryFilter"] | null;
            /**
             * Mode
             * @enum {string}
             */
            mode: "ai" | "plain_search";
            /**
             * Models
             * @default []
             */
            models: components["schemas"]["ModelHit"][];
            /**
             * Needs Confirmation
             * @default false
             */
            needs_confirmation: boolean;
            /** Notice */
            notice?: string | null;
            plate_filter?: components["schemas"]["PlateFilter"] | null;
            /**
             * Plates
             * @default []
             */
            plates: components["schemas"]["PlateAnswer"][];
            /**
             * Plates Missing Estimate
             * @default []
             */
            plates_missing_estimate: components["schemas"]["PlateAnswer"][];
            /**
             * Print Checks
             * @default []
             */
            print_checks: components["schemas"]["PrintCheck"][];
            /**
             * Sample
             * @default false
             */
            sample: boolean;
            /**
             * Shortfalls
             * @default []
             */
            shortfalls: components["schemas"]["filamentry__ai__answers__Shortfall"][];
            /**
             * Suggest For
             * @default []
             */
            suggest_for: components["schemas"]["ModelChoice"][];
        };
        /** AnswerLink */
        AnswerLink: {
            /** Code */
            code: string | null;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Is Demo */
            is_demo: boolean;
            /** Kind */
            kind: string;
            /** Name */
            name: string;
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            type: "link";
        };
        /** AnswerRequest */
        AnswerRequest: {
            answer: components["schemas"]["AlertAnswer"] | null;
        };
        /** AnswerSource */
        AnswerSource: {
            /** Id */
            id: string | null;
            /** Kind */
            kind: string;
            /** Line */
            line: (components["schemas"]["AnswerText"] | components["schemas"]["AnswerValue"] | components["schemas"]["AnswerLink"])[];
        };
        /** AnswerText */
        AnswerText: {
            /** Text */
            text: string;
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            type: "text";
        };
        /**
         * AnswerValue
         * @description A number, date or word that the app filled in, never the model.
         */
        AnswerValue: {
            kind: components["schemas"]["ValueKind"];
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            type: "value";
            /** Value */
            value: string;
        };
        /** ApprovedFilament */
        ApprovedFilament: {
            /** Colour Name */
            colour_name: string | null;
            /** Material */
            material: string | null;
        };
        /** ArchivedMatch */
        ArchivedMatch: {
            /** Is Demo */
            is_demo: boolean;
            /**
             * Model Id
             * Format: uuid
             */
            model_id: string;
            /** Model Name */
            model_name: string;
        };
        /** ArchivedPart */
        ArchivedPart: {
            /**
             * Id
             * Format: uuid
             */
            id: string;
            kind: components["schemas"]["PartKind"];
            /** Name */
            name: string | null;
            /** Quantity */
            quantity: number;
            /** Version */
            version: number;
        };
        /** ArchiveRequest */
        ArchiveRequest: {
            /** Archived */
            archived: boolean;
            /** Model Ids */
            model_ids: string[];
        };
        /** AskedQuestion */
        AskedQuestion: {
            answer: components["schemas"]["WrittenAnswer"] | null;
            /**
             * Asked At
             * Format: date-time
             */
            asked_at: string;
            /** Candidates */
            candidates: components["schemas"]["AnswerLink"][];
            change: components["schemas"]["LibraryChangeOut"] | null;
            /** Doing */
            doing: string | null;
            filters: components["schemas"]["QuestionFilters"] | null;
            /** Finished At */
            finished_at: string | null;
            /** Is Subject Chosen */
            is_subject_chosen: boolean;
            /** Longest Wait S */
            longest_wait_s: number | null;
            /** Model Name */
            model_name: string | null;
            outcome: components["schemas"]["QuestionOutcome"] | null;
            print_check: components["schemas"]["PrintCheckOut"] | null;
            /** Question */
            question: string | null;
            /** Questions Before */
            questions_before: number | null;
            /** Refused Printer Command */
            refused_printer_command: boolean;
            /**
             * Run Id
             * Format: uuid
             */
            run_id: string;
            /** Sample */
            sample: boolean;
            status: components["schemas"]["RunStatus"];
            subject: components["schemas"]["AnswerLink"] | null;
        };
        /** AskRequest */
        AskRequest: {
            /** Model Id */
            model_id?: string | null;
            /** Question */
            question: string;
        };
        /** AskResult */
        AskResult: {
            answer: components["schemas"]["Answer"];
            /** Run Id */
            run_id: string | null;
            status: components["schemas"]["RunStatus"] | null;
        };
        /**
         * AttemptCostView
         * @description ``known_cost`` null: unknown. ``complete`` false: a part of the cost is missing.
         */
        AttemptCostView: {
            /** Complete */
            complete: boolean;
            /** Is Minimum */
            is_minimum: boolean;
            /** Known Cost */
            known_cost: string | null;
        };
        /**
         * AttemptOrigin
         * @enum {string}
         */
        AttemptOrigin: "observed" | "manual" | "imported";
        /**
         * AttemptState
         * @description One real try. ``ended_unknown``: it ended in a gap, and nobody has said how.
         * @enum {string}
         */
        AttemptState: "running" | "succeeded" | "failed" | "cancelled" | "ended_unknown";
        /**
         * AttemptUsageView
         * @description ``complete`` false is "partly settled". ``history`` holds the corrected lines.
         */
        AttemptUsageView: {
            /**
             * Attempt Id
             * Format: uuid
             */
            attempt_id: string;
            /** Complete */
            complete: boolean;
            cost: components["schemas"]["AttemptCostView"];
            /** History */
            history: components["schemas"]["SettledUsageLineView"][];
            /** Lines */
            lines: components["schemas"]["SettledUsageLineView"][];
            /** Planned Run Id */
            planned_run_id: string | null;
            /** Settlement Number */
            settlement_number: number;
            /** Simulated */
            simulated: boolean;
            /** Total G */
            total_g: string | null;
            /** Total Is Minimum */
            total_is_minimum: boolean;
        };
        /** AttemptView */
        AttemptView: {
            /** Confirmed At */
            confirmed_at: string | null;
            /** Contents */
            contents: components["schemas"]["ContentView"][];
            /** Contents Known */
            contents_known: boolean;
            /** Elapsed S */
            elapsed_s: number | null;
            end: components["schemas"]["PrintEnd"];
            /** End Seen */
            end_seen: boolean;
            /** Ended After */
            ended_after: string | null;
            /** Ended By */
            ended_by: string | null;
            /** Form Is Folded */
            form_is_folded: boolean;
            /** Has Photo */
            has_photo: boolean;
            /** History Grams */
            history_grams: string | null;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Is Demo */
            is_demo: boolean;
            /** Joined Late */
            joined_late: boolean;
            /** Label */
            label: string | null;
            match: components["schemas"]["MatchView"] | null;
            /** Merge Candidates */
            merge_candidates: string[];
            /** Notes */
            notes: string | null;
            origin: components["schemas"]["AttemptOrigin"];
            owner_result: components["schemas"]["OwnerResult"] | null;
            /** Planned Run Id */
            planned_run_id: string | null;
            /** Plate Id */
            plate_id: string | null;
            /** Possible Duplicate */
            possible_duplicate: boolean;
            /** Printer Id */
            printer_id: string | null;
            /** Removed At */
            removed_at: string | null;
            /** Settlement Complete */
            settlement_complete: boolean;
            /** Settlement Number */
            settlement_number: number | null;
            /** Simulated */
            simulated: boolean;
            /** Started At */
            started_at: string | null;
            state: components["schemas"]["AttemptState"];
            /** Suggested Lines */
            suggested_lines: components["schemas"]["SuggestedLineView"][];
            /** Undo Id */
            undo_id?: string | null;
            /** Usage Confirmed */
            usage_confirmed: boolean;
            /** Usage Lines */
            usage_lines: components["schemas"]["UsageLineView"][];
            /** Version */
            version: number;
            waiting_because: components["schemas"]["WaitingBecause"] | null;
        };
        /** AutomaticTagsChanged */
        AutomaticTagsChanged: {
            /** Changed */
            changed: number;
            /** Event Id */
            event_id: string | null;
            /** Event Ids */
            event_ids: string[];
        };
        /** AutomaticTagsRequest */
        AutomaticTagsRequest: {
            /** Suggestion Ids */
            suggestion_ids: string[];
        };
        /**
         * AvoidRevision
         * @description A revision that failed or fits poorly, also when a newer one fits (D1, "Avoid").
         */
        AvoidRevision: {
            kind: components["schemas"]["TroubleKind"];
            /** Note */
            note: string | null;
            /** Note Says Why */
            note_says_why: boolean;
            /** Part Name */
            part_name: string | null;
            /** Revision Label */
            revision_label: string;
        };
        /**
         * BackInSlot
         * @description ``is_back`` false: the spool is not in a slot now. ``left``: the slot it was taken out of,
         *     because undoing marks it as used up again.
         */
        BackInSlot: {
            /** Is Back */
            is_back: boolean;
            left: components["schemas"]["SlotRefOut"] | null;
            spool: components["schemas"]["SpoolRefOut"];
        };
        /**
         * BackupChoiceOut
         * @description One of "Go back to". ``name`` goes in the command of the guide.
         */
        BackupChoiceOut: {
            /**
             * At
             * Format: date-time
             */
            at: string;
            /** Changes Since */
            changes_since: number | null;
            /** Is Suggested */
            is_suggested: boolean;
            /** Made Before Restore At */
            made_before_restore_at: string | null;
            /** Name */
            name: string;
            /** Size Bytes */
            size_bytes: number | null;
            whose: components["schemas"]["Whose"];
        };
        /** BackupOut */
        BackupOut: {
            /** At */
            at: string | null;
            /** Name */
            name: string;
            problem: components["schemas"]["BackupProblem"] | null;
            /** Size Bytes */
            size_bytes: number | null;
            state: components["schemas"]["BackupState"];
        };
        /**
         * BackupProblem
         * @description Why a backup failed. ``scripts/backup`` writes these words.
         * @enum {string}
         */
        BackupProblem: "no_room" | "file_missing" | "file_damaged" | "database_copy" | "file_copy" | "stopped" | "no_folder" | "restore_halfway" | "cut_off";
        /** BackupsOut */
        BackupsOut: {
            /** Can Read Folder */
            can_read_folder: boolean;
            /** Choices */
            choices: components["schemas"]["BackupChoiceOut"][];
            /** Good Count */
            good_count: number;
            /** Good Size Bytes */
            good_size_bytes: number | null;
            /** Is Restore Halfway */
            is_restore_halfway: boolean;
            /** Is Running */
            is_running: boolean;
            last_good: components["schemas"]["BackupOut"] | null;
            last_restore: components["schemas"]["RestoreOut"] | null;
            last_try: components["schemas"]["BackupOut"] | null;
            /** None Since Restore At */
            none_since_restore_at: string | null;
            /** Other Data Count */
            other_data_count: number;
            /** Own Models Since */
            own_models_since: number;
            /** Shows Stopped Restore */
            shows_stopped_restore: boolean;
        };
        /**
         * BackupState
         * @enum {string}
         */
        BackupState: "running" | "good" | "failed";
        /**
         * BalanceExplanationView
         * @description Start at ``anchor`` and add ``counted``. The anchor already contains ``contained``.
         */
        BalanceExplanationView: {
            anchor: components["schemas"]["LedgerStepView"] | null;
            /** Available G */
            available_g: string | null;
            /** Contained */
            contained: components["schemas"]["LedgerStepView"][];
            /** Counted */
            counted: components["schemas"]["LedgerStepView"][];
            /** Net G */
            net_g: string | null;
            /** Reservations */
            reservations: components["schemas"]["SpoolReservationView"][];
            /**
             * Reserved G
             * Format: decimal
             * @example 12.5
             */
            reserved_g: string;
            /**
             * Spool Id
             * Format: uuid
             */
            spool_id: string;
        };
        /**
         * Belongs
         * @description Where a file goes. It answers the questions about that, and it is "Add as" too.
         * @enum {string}
         */
        Belongs: "new_model" | "whole_model" | "project" | "older_file" | "revision" | "new_revision" | "first_shape" | "plate" | "new_plate";
        /**
         * BelongsTo
         * @description Which IDs count depends on ``kind``; the others are refused when the file is added.
         */
        BelongsTo: {
            /**
             * Contents
             * @default []
             */
            contents: components["schemas"]["PlateCopiesIn"][];
            kind: components["schemas"]["Belongs"];
            /** Model Id */
            model_id?: string | null;
            /** Part Id */
            part_id?: string | null;
            /** Plate Id */
            plate_id?: string | null;
            /** Revision Id */
            revision_id?: string | null;
        };
        /**
         * BelongsToIn
         * @description A plate, a project, or an existing model; with none, a new model.
         */
        BelongsToIn: {
            /** Model Id */
            model_id?: string | null;
            /** New Model Name */
            new_model_name?: string | null;
            /** Plate Id */
            plate_id?: string | null;
            /** Project Id */
            project_id?: string | null;
            /** Version */
            version: number;
        };
        /** Body_ai_add_trial_frame */
        Body_ai_add_trial_frame: {
            expected?: components["schemas"]["DetectionKind"] | null;
            /**
             * File
             * Format: binary
             */
            file: string;
            /** Offset S */
            offset_s: number;
        };
        /** Body_ai_upload_trial_picture */
        Body_ai_upload_trial_picture: {
            /**
             * File
             * Format: binary
             */
            file: string;
        };
        /** Body_imports_replace_import_file */
        Body_imports_replace_import_file: {
            /**
             * File
             * Format: binary
             */
            file: string;
        };
        /** Body_imports_upload_files */
        Body_imports_upload_files: {
            /** Files */
            files: string[];
            /**
             * Keep Duplicates
             * @default false
             */
            keep_duplicates: boolean;
            /** Model Id */
            model_id?: string | null;
            /** New Model Name */
            new_model_name?: string | null;
            /** Revision Id */
            revision_id?: string | null;
            /** @default new_model */
            target: components["schemas"]["ImportTargetKind"];
        };
        /** Body_imports_upload_import */
        Body_imports_upload_import: {
            device?: components["schemas"]["Device"] | null;
            /**
             * Drop Id
             * Format: uuid
             */
            drop_id: string;
            /**
             * File
             * Format: binary
             */
            file: string;
        };
        /** Body_imports_upload_sliced_file */
        Body_imports_upload_sliced_file: {
            /**
             * File
             * Format: binary
             */
            file: string;
        };
        /** Body_imports_upload_to_model_draft */
        Body_imports_upload_to_model_draft: {
            /**
             * File
             * Format: binary
             */
            file: string;
        };
        /** Body_printer_add_attempt_photo */
        Body_printer_add_attempt_photo: {
            /**
             * Photo
             * Format: binary
             */
            photo: string;
            /** Version */
            version: number;
        };
        /** Body_printer_upload_print_photo */
        Body_printer_upload_print_photo: {
            /**
             * Photo
             * Format: binary
             */
            photo: string;
        };
        /**
         * BulkAnswer
         * @description The result per model. What could be done is done, also when other models were refused.
         */
        BulkAnswer: {
            /** Changed */
            changed: number;
            /** Event Id */
            event_id: string | null;
            /** Items */
            items: components["schemas"]["BulkItemOut"][];
        };
        /** BulkCollections */
        BulkCollections: {
            /**
             * Add
             * @default []
             */
            add: string[];
            /** Model Ids */
            model_ids: string[];
            /**
             * Remove
             * @default []
             */
            remove: string[];
        };
        /** BulkFavourites */
        BulkFavourites: {
            /** Favourite */
            favourite: boolean;
            /** Model Ids */
            model_ids: string[];
        };
        /** BulkItemOut */
        BulkItemOut: {
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Name */
            name: string | null;
            problem: components["schemas"]["Problem"] | null;
            /**
             * State
             * @enum {string}
             */
            state: "done" | "refused";
        };
        /** BulkTags */
        BulkTags: {
            /**
             * Add
             * @default []
             */
            add: string[];
            /** Model Ids */
            model_ids: string[];
            /**
             * Remove
             * @default []
             */
            remove: string[];
        };
        /**
         * CameraProblem
         * @description The sorts of problem that a picture can show.
         * @enum {string}
         */
        CameraProblem: "loose_strands" | "lifted_corner" | "part_moved";
        /** CameraView */
        CameraView: {
            /** Age S */
            age_s: number | null;
            /** Frozen */
            frozen: boolean;
            /** Has Frame */
            has_frame: boolean;
            /** Received At */
            received_at: string | null;
            state: components["schemas"]["SignalState"];
        };
        /**
         * CandidateFact
         * @enum {string}
         */
        CandidateFact: "matches" | "differs" | "unknown";
        /**
         * CannotJudge
         * @description Only the facts that belong to ``code`` are filled in.
         */
        CannotJudge: {
            code: components["schemas"]["CannotJudgeCode"];
            /** Colour Name */
            colour_name?: string | null;
            /**
             * Is Only Spool
             * @default false
             */
            is_only_spool: boolean;
            /** Material */
            material?: string | null;
            /** Needed G */
            needed_g?: string | null;
            /** Part Name */
            part_name?: string | null;
            /** Pieces Held */
            pieces_held?: number | null;
            /** Pieces Needed */
            pieces_needed?: number | null;
            plate?: components["schemas"]["PlateRef"] | null;
            /** Plates */
            plates?: number | null;
            print?: components["schemas"]["PrintRef"] | null;
            slot?: components["schemas"]["SlotRef"] | null;
            spool?: components["schemas"]["filamentry__planner__contracts__SpoolRef"] | null;
        };
        /**
         * CannotJudgeCode
         * @description Why nobody can tell. The first that applies, in the order of docs/design/D1.md.
         * @enum {string}
         */
        CannotJudgeCode: "no_file" | "no_material" | "no_colour" | "old_estimate" | "not_confirmed" | "no_estimate" | "incomplete_estimate" | "too_few_pieces" | "never_weighed" | "slot_unknown" | "spool_in_use" | "check_ran_out";
        /**
         * Capability
         * @enum {string}
         */
        Capability: "telemetry" | "temperatures" | "progress" | "eta" | "channels" | "camera" | "job_transitions" | "device_alerts";
        /**
         * CapabilitySupport
         * @enum {string}
         */
        CapabilitySupport: "supported" | "unverified" | "temporarily_missing" | "unsupported";
        /**
         * CatalogueChoices
         * @description Per choice how many models are left with it, while the other filters stay as they are.
         */
        CatalogueChoices: {
            /** Estimates */
            estimates: components["schemas"]["filamentry__library__contracts_browse__Choice"][];
            library: components["schemas"]["FilterChoices"];
            on_hand: components["schemas"]["OnHandCounts"] | null;
            /** Total */
            total: number;
        };
        /**
         * CatalogueContents
         * @description The contents list beside the grid. Every number but ``archived`` leaves out archived ones.
         */
        CatalogueContents: {
            /** Collections */
            collections: components["schemas"]["CollectionInfo"][];
            counts: components["schemas"]["LibraryCounts"];
            /** Saved Searches */
            saved_searches: components["schemas"]["SavedSearchCount"][];
        };
        /** CatalogueList */
        CatalogueList: {
            /** Items */
            items: components["schemas"]["ModelSummary"][];
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
            search: components["schemas"]["SearchOutcome"] | null;
            /** Total */
            total: number;
        };
        /** CatalogueSuggestions */
        CatalogueSuggestions: {
            library: components["schemas"]["Suggestions"];
            spool: components["schemas"]["SpoolSuggestion"] | null;
        };
        /**
         * Change
         * @description What was changed. ``event_id`` is what Undo takes; null when nothing had to change.
         */
        Change: {
            /** Event Id */
            event_id: string | null;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Models */
            models?: number | null;
        };
        /** ChangedPictures */
        ChangedPictures: {
            /** Changed */
            changed: number;
            /** Picture Ids */
            picture_ids: string[];
        };
        /**
         * ChangedPrint
         * @description ``has_unknown_spool``: for a part of the print nobody will know what was in the slot.
         */
        ChangedPrint: {
            /** After */
            after: components["schemas"]["SpoolRefOut"][];
            /**
             * Attempt Id
             * Format: uuid
             */
            attempt_id: string;
            /** Before */
            before: components["schemas"]["SpoolRefOut"][];
            change: components["schemas"]["PrintChange"];
            /** Has Unknown Spool */
            has_unknown_spool: boolean;
            /** Is Running */
            is_running: boolean;
            /** Name */
            name: string | null;
            /** Started At */
            started_at: string | null;
        };
        /**
         * ChangedSince
         * @description What changed since the suggestion was made. It then can't be accepted.
         * @enum {string}
         */
        ChangedSince: "name" | "notes" | "other_names" | "revision" | "tags" | "filament_or_plan" | "prints";
        /**
         * ChangeFolderIn
         * @description A field that isn't sent stays as it is.
         */
        ChangeFolderIn: {
            /** Collection */
            collection?: string | null;
            interval?: components["schemas"]["CheckInterval"] | null;
            /** Is Paused */
            is_paused?: boolean | null;
            /** Name */
            name?: string | null;
            /** Version */
            version: number;
        };
        /** ChangeItem */
        ChangeItem: {
            /** Is Demo */
            is_demo: boolean;
            /** Is Removed */
            is_removed: boolean;
            /**
             * Model Id
             * Format: uuid
             */
            model_id: string;
            /** Name */
            name: string;
        };
        /** ChangePanelRequest */
        ChangePanelRequest: {
            /**
             * Panel Id
             * Format: uuid
             */
            panel_id: string;
        };
        /** ChangePasswordRequest */
        ChangePasswordRequest: {
            /**
             * Current Password
             * Format: password
             */
            current_password: string;
            /**
             * New Password
             * Format: password
             */
            new_password: string;
        };
        /**
         * ChangeSort
         * @enum {string}
         */
        ChangeSort: "new_collection" | "collection_models" | "tag_models";
        /**
         * ChangeState
         * @enum {string}
         */
        ChangeState: "open" | "saving" | "accepted" | "turned_down" | "ended" | "undone";
        /** ChannelIn */
        ChannelIn: {
            /** Channel */
            channel: number;
            /** Colour Hex */
            colour_hex?: string | null;
            /** Colour Name */
            colour_name?: string | null;
            /** Grams */
            grams?: string | null;
            /** Material */
            material?: string | null;
        };
        /** ChannelOut */
        ChannelOut: {
            /** Channel */
            channel: number;
            /** Colour Hex */
            colour_hex: string | null;
            /** Colour Name */
            colour_name: string | null;
            /** Grams */
            grams: string | null;
            /** Material */
            material: string | null;
        };
        /** CheckAgain */
        CheckAgain: {
            /**
             * Loaded Only
             * @default false
             */
            loaded_only: boolean;
            /** Model Ids */
            model_ids: string[];
        };
        /** CheckedAgain */
        CheckedAgain: {
            /** Verdicts */
            verdicts: components["schemas"]["MaterialVerdict"][];
        };
        /**
         * CheckedPrint
         * @description A print with its coverage. ``coverage`` None: it was never checked.
         */
        CheckedPrint: {
            /** Alerts */
            alerts: components["schemas"]["PrintAlert"][];
            /**
             * Attempt Id
             * Format: uuid
             */
            attempt_id: string;
            coverage: components["schemas"]["PrintCoverageOut"] | null;
            /** Is Demo */
            is_demo: boolean;
            /** Name */
            name: string;
            /** Started At */
            started_at: string | null;
        };
        /** CheckedProblem */
        CheckedProblem: {
            /**
             * Alert Id
             * Format: uuid
             */
            alert_id: string;
            handling: components["schemas"]["Handling"];
            /** Is In Newest Check */
            is_in_newest_check: boolean;
            /** Kind */
            kind: string;
            /**
             * Last Seen At
             * Format: date-time
             */
            last_seen_at: string;
        };
        /**
         * CheckInterval
         * @enum {string}
         */
        CheckInterval: "10m" | "30m" | "1h" | "1d";
        /**
         * ChoiceOut
         * @description One model, project, revision or plate that the file can belong to, best first.
         */
        ChoiceOut: {
            /**
             * Is Archived
             * @default false
             */
            is_archived: boolean;
            /**
             * Is Demo
             * @default false
             */
            is_demo: boolean;
            kind: components["schemas"]["Belongs"];
            match?: components["schemas"]["ShapeMatch"] | null;
            /**
             * Model Id
             * Format: uuid
             */
            model_id: string;
            /** Model Name */
            model_name: string;
            /** Part Id */
            part_id?: string | null;
            /** Part Name */
            part_name?: string | null;
            /** Plate Id */
            plate_id?: string | null;
            /** Plate Name */
            plate_name?: string | null;
            /** Plate Number */
            plate_number?: string | null;
            /**
             * Reasons
             * @default []
             */
            reasons: string[];
            /** Revision Id */
            revision_id?: string | null;
            /** Revision Label */
            revision_label?: string | null;
        };
        /** ChooseValueIn */
        ChooseValueIn: {
            /**
             * Kind
             * @enum {string}
             */
            kind: "plate_total" | "duration";
            /**
             * Origin
             * @enum {string}
             */
            origin: "slice_results" | "gcode" | "filament_sum";
        };
        /**
         * ChosenFilter
         * @description One filter of the library with its values, as the address of the page names it.
         */
        ChosenFilter: {
            /** Name */
            name: string;
            /** Values */
            values: string[];
        };
        /**
         * ChosenSpoolBody
         * @description The spool for one colour of a plate. Without a set number it is for every set.
         */
        ChosenSpoolBody: {
            /** Channel */
            channel: number;
            /**
             * Is Approved
             * @default false
             */
            is_approved: boolean;
            /**
             * Plate Id
             * Format: uuid
             */
            plate_id: string;
            /** Set Number */
            set_number?: number | null;
            /**
             * Spool Id
             * Format: uuid
             */
            spool_id: string;
        };
        /** ClearedOut */
        ClearedOut: {
            /** Freed Bytes */
            freed_bytes: number;
            /** Has Room For Previews */
            has_room_for_previews: boolean;
        };
        /**
         * ClosedBy
         * @enum {string}
         */
        ClosedBy: "problem" | "owner" | "monitoring_paused" | "no_longer_watched";
        /** CloseModel */
        CloseModel: {
            /**
             * Model Id
             * Format: uuid
             */
            model_id: string;
            /** Name */
            name: string;
            reason: components["schemas"]["MeaningReason"];
            /** Sample */
            sample: boolean;
        };
        /** CollectionCreate */
        CollectionCreate: {
            /** Name */
            name: string;
        };
        /** CollectionInfo */
        CollectionInfo: {
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /**
             * Last Used At
             * Format: date-time
             */
            last_used_at: string;
            /** Models */
            models: number;
            /** Name */
            name: string;
            /** Version */
            version: number;
        };
        /** CollectionRename */
        CollectionRename: {
            /** Name */
            name: string;
            /** Version */
            version: number;
        };
        /**
         * ColourAnswerRequest
         * @description "White is right", although the printer reports this colour there.
         */
        ColourAnswerRequest: {
            /** Channel */
            channel?: number | null;
            /**
             * Printer Id
             * Format: uuid
             */
            printer_id: string;
            /** Reported Colour */
            reported_colour: string;
            slot_kind: components["schemas"]["SlotKind"];
            /**
             * Spool Id
             * Format: uuid
             */
            spool_id: string;
        };
        /**
         * ComparedRow
         * @enum {string}
         */
        ComparedRow: "height" | "footprint" | "note" | "material" | "used" | "estimate" | "print_time" | "result";
        /** ComparedValueOut */
        ComparedValueOut: {
            /** Key */
            key: string | null;
            /** Made For */
            made_for: string | null;
            /** Now */
            now: string | null;
            /** Row */
            row: string;
        };
        /**
         * Confidence
         * @enum {string}
         */
        Confidence: "certain" | "likely" | "unsure";
        /**
         * ConfirmedPrint
         * @description A confirmed print whose grams came off a spool that wasn't in the slot after all.
         */
        ConfirmedPrint: {
            /**
             * Attempt Id
             * Format: uuid
             */
            attempt_id: string;
            from_spool: components["schemas"]["SpoolRefOut"];
            /** Grams */
            grams: string | null;
            /** Name */
            name: string | null;
            /** Settlement Number */
            settlement_number: number;
            /** Started At */
            started_at: string | null;
        };
        /** ConfirmFiguresIn */
        ConfirmFiguresIn: {
            /**
             * Also
             * @default []
             */
            also: string[];
            /** Outcome Key */
            outcome_key: string;
        };
        /** ConfirmRequest */
        ConfirmRequest: {
            /** Basis */
            basis?: string | null;
            /**
             * Contents
             * @default []
             */
            contents: components["schemas"]["ContentResultRequest"][];
            /** Corrects */
            corrects?: number | null;
            /** Elapsed S */
            elapsed_s?: number | null;
            /** Lines */
            lines?: components["schemas"]["UsageLineRequest"][] | null;
            /**
             * Not Used
             * @default []
             */
            not_used: components["schemas"]["KeptValue"][];
            /** Notes */
            notes?: string | null;
            /** Outcome */
            outcome?: ("succeeded" | "failed" | "cancelled") | null;
            photo?: components["schemas"]["PhotoChoice"] | null;
            result?: components["schemas"]["OwnerResult"] | null;
            times?: components["schemas"]["TimesRequest"] | null;
            /** Version */
            version: number;
        };
        /** ConflictValueOut */
        ConflictValueOut: {
            /** Amount */
            amount: string;
            /** Origin */
            origin: string;
        };
        /** ConnectionDetails */
        ConnectionDetails: {
            camera: components["schemas"]["StreamDetails"] | null;
            printer: components["schemas"]["PrinterView"];
            status: components["schemas"]["StreamDetails"];
            /** Support */
            support: {
                [key: string]: components["schemas"]["AbilityState"];
            };
            /** Watching Paused Until */
            watching_paused_until: string | null;
        };
        /**
         * ConnectionProblem
         * @description Why the printer or its camera gives nothing usable.
         * @enum {string}
         */
        ConnectionProblem: "no_answer" | "refused" | "no_free_connection" | "unreadable_status" | "damaged_pictures" | "same_picture";
        /**
         * ConnectionStep
         * @enum {string}
         */
        ConnectionStep: "address" | "text" | "pictures" | "meaning";
        /**
         * ConnectionTest
         * @description Four steps, always in this order.
         */
        ConnectionTest: {
            /** Steps */
            steps: components["schemas"]["StepResult"][];
            /**
             * Tested At
             * Format: date-time
             */
            tested_at: string;
        };
        /** ConnectionView */
        ConnectionView: {
            /** Diagnostics */
            diagnostics: string[];
            /** Last Contact At */
            last_contact_at: string | null;
            /** Last Error */
            last_error: string | null;
            /** Last Error At */
            last_error_at: string | null;
            /** Last Success At */
            last_success_at: string | null;
            /** Reconnect Count */
            reconnect_count: number;
        };
        /** ContentCopies */
        ContentCopies: {
            /** Copies */
            copies: number;
            /**
             * Revision Id
             * Format: uuid
             */
            revision_id: string;
        };
        /** ContentResultRequest */
        ContentResultRequest: {
            /** Failed */
            failed?: number | null;
            fit?: components["schemas"]["FitResult"] | null;
            /** Good */
            good?: number | null;
            /**
             * Revision Id
             * Format: uuid
             */
            revision_id: string;
        };
        /** ContentsRequest */
        ContentsRequest: {
            /** Contents */
            contents: components["schemas"]["ContentCopies"][];
            /**
             * Is Everything
             * @default false
             */
            is_everything: boolean;
            /**
             * Not Used
             * @default []
             */
            not_used: components["schemas"]["KeptValue"][];
            /** Version */
            version: number;
        };
        /** ContentView */
        ContentView: {
            /** Copies */
            copies: number;
            /** Failed */
            failed: number | null;
            fit: components["schemas"]["FitResult"] | null;
            /** Good */
            good: number | null;
            /** Model Name */
            model_name: string | null;
            /** Part Name */
            part_name: string | null;
            /** Proposed Failed */
            proposed_failed: number | null;
            /** Proposed Good */
            proposed_good: number | null;
            /**
             * Revision Id
             * Format: uuid
             */
            revision_id: string;
            /** Revision Label */
            revision_label: string | null;
        };
        /** ControlsOut */
        ControlsOut: {
            /** Ask Enabled */
            ask_enabled: boolean;
            /** Auto Accept Tags */
            auto_accept_tags: boolean;
            /** Auto Generate */
            auto_generate: boolean;
            /** Background Expiry S */
            background_expiry_s: number;
            /** Detection Enabled */
            detection_enabled: boolean;
            /** Detection Persistence S */
            detection_persistence_s: number;
            detection_sensitivity: components["schemas"]["Sensitivity"];
            /** Enabled */
            enabled: boolean;
            /** Queue Limit */
            queue_limit: number;
            /** Run Timeout S */
            run_timeout_s: number;
            /** Summaries Enabled */
            summaries_enabled: boolean;
            /** Tags Enabled */
            tags_enabled: boolean;
            /** Version */
            version: number;
        };
        /** ControlsUpdate */
        ControlsUpdate: {
            /** Ask Enabled */
            ask_enabled: boolean;
            /** Auto Accept Tags */
            auto_accept_tags: boolean;
            /** Auto Generate */
            auto_generate: boolean;
            /** Background Expiry S */
            background_expiry_s: number;
            /** Detection Enabled */
            detection_enabled: boolean;
            /** Detection Persistence S */
            detection_persistence_s: number;
            detection_sensitivity: components["schemas"]["Sensitivity"];
            /** Enabled */
            enabled: boolean;
            /** Queue Limit */
            queue_limit: number;
            /** Run Timeout S */
            run_timeout_s: number;
            /** Summaries Enabled */
            summaries_enabled: boolean;
            /** Tags Enabled */
            tags_enabled: boolean;
            /** Version */
            version: number;
        };
        /**
         * Copies
         * @description A total is null while some print is unchecked or unknown.
         *
         *     Simulated prints count for a sample model and for nothing else.
         */
        Copies: {
            /** Confirmed Failed */
            confirmed_failed: number;
            /** Confirmed Good */
            confirmed_good: number;
            /** Failed */
            failed: number | null;
            /** Good */
            good: number | null;
            /** Prints With Unknown Contents */
            prints_with_unknown_contents: number;
            /** Prints Without Counts */
            prints_without_counts: number;
            /** Simulated Prints */
            simulated_prints: number;
        };
        /** CorrectedCountOut */
        CorrectedCountOut: {
            /** Corrected */
            corrected: number;
            /** Total */
            total: number;
        };
        /**
         * Correction
         * @description A typed word that finds nothing, and the word that was searched instead.
         */
        Correction: {
            /** Typed */
            typed: string;
            /** Used */
            used: string;
        };
        /** CoverageOut */
        CoverageOut: {
            /**
             * Attempt Id
             * Format: uuid
             */
            attempt_id: string;
            /** Attempt Started At */
            attempt_started_at: string | null;
            /** Checked */
            checked: number;
            /** End Unknown */
            end_unknown: boolean;
            /** Expected */
            expected: number;
            /** Label */
            label?: string | null;
            /** Last Usable Frame At */
            last_usable_frame_at: string | null;
            /** Missed Reasons */
            missed_reasons: {
                [key: string]: number;
            };
            /** Possible Issues */
            possible_issues: string[];
            /** Printer Id */
            printer_id?: string | null;
            /** Start Unknown */
            start_unknown: boolean;
            /** Verdict */
            verdict: string;
            /** Watched From */
            watched_from: string | null;
            /** Watched Until */
            watched_until: string | null;
        };
        /** CoverageStretch */
        CoverageStretch: {
            /**
             * Began At
             * Format: date-time
             */
            began_at: string;
            /**
             * Ended At
             * Format: date-time
             */
            ended_at: string;
            /**
             * Kind
             * @enum {string}
             */
            kind: "checked" | "not_checked" | "paused";
            /** Looks */
            looks: number;
            reason: components["schemas"]["MissReason"] | null;
        };
        /** DateInFileOut */
        DateInFileOut: {
            /** At */
            at: string | null;
            /**
             * Day
             * Format: date
             */
            day: string;
        };
        /**
         * DateKind
         * @enum {string}
         */
        DateKind: "away" | "home";
        /** DateNoteOut */
        DateNoteOut: {
            /** Code */
            code: string;
            /** Moments */
            moments: components["schemas"]["DateInFileOut"][];
        };
        /** DatesChange */
        DatesChange: {
            /**
             * First Day
             * Format: date
             */
            first_day: string;
            /** From Time */
            from_time: string;
            kind: components["schemas"]["DateKind"];
            /**
             * Last Day
             * Format: date
             */
            last_day: string;
            /** Until Time */
            until_time: string;
            /** Version */
            version: number;
        };
        /** DatesRemoved */
        DatesRemoved: {
            /**
             * Event Id
             * Format: uuid
             */
            event_id: string;
        };
        /** DatesRequest */
        DatesRequest: {
            /**
             * First Day
             * Format: date
             */
            first_day: string;
            /** From Time */
            from_time: string;
            kind: components["schemas"]["DateKind"];
            /**
             * Last Day
             * Format: date
             */
            last_day: string;
            /** Until Time */
            until_time: string;
        };
        /** DatesSaved */
        DatesSaved: {
            /** Event Id */
            event_id: string | null;
            /**
             * First Day
             * Format: date
             */
            first_day: string;
            /** From Time */
            from_time: string;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Is Demo */
            is_demo: boolean;
            kind: components["schemas"]["DateKind"];
            /**
             * Last Day
             * Format: date
             */
            last_day: string;
            /** Until Time */
            until_time: string;
            /** Version */
            version: number;
        };
        /** DatesView */
        DatesView: {
            /**
             * First Day
             * Format: date
             */
            first_day: string;
            /** From Time */
            from_time: string;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Is Demo */
            is_demo: boolean;
            kind: components["schemas"]["DateKind"];
            /**
             * Last Day
             * Format: date
             */
            last_day: string;
            /** Until Time */
            until_time: string;
            /** Version */
            version: number;
        };
        /** Decision */
        Decision: {
            /** Accept */
            accept: boolean;
            library_filter?: components["schemas"]["LibraryFilter"] | null;
            plate_filter?: components["schemas"]["PlateFilter"] | null;
            /**
             * Proposal Id
             * Format: uuid
             */
            proposal_id: string;
            /** Value */
            value?: string | null;
        };
        /** DecisionResult */
        DecisionResult: {
            /** Error */
            error?: string | null;
            /** Error Code */
            error_code?: string | null;
            /** Message */
            message?: string | null;
            /**
             * Proposal Id
             * Format: uuid
             */
            proposal_id: string;
            status: components["schemas"]["ProposalStatus"] | null;
        };
        /** DecisionResults */
        DecisionResults: {
            /** Results */
            results: components["schemas"]["DecisionResult"][];
        };
        /** DecisionsRequest */
        DecisionsRequest: {
            /** Decisions */
            decisions: components["schemas"]["Decision"][];
        };
        /** DeletedFile */
        DeletedFile: {
            /** Name */
            name: string;
            /** Size Bytes */
            size_bytes: number;
        };
        /** DeletedPictures */
        DeletedPictures: {
            /** Deleted */
            deleted: number;
        };
        /** DeletedSpool */
        DeletedSpool: {
            /**
             * Spool Id
             * Format: uuid
             */
            spool_id: string;
        };
        /** DeletionOut */
        DeletionOut: {
            preview: components["schemas"]["DeletionPreview"];
            refusal: components["schemas"]["Refusal"] | null;
        };
        /** DeletionPreview */
        DeletionPreview: {
            /** Files Deleted */
            files_deleted: components["schemas"]["DeletedFile"][];
            /** Files Kept */
            files_kept: components["schemas"]["KeptFile"][];
            /** Is In Watched Folder */
            is_in_watched_folder: boolean;
            /**
             * Model Id
             * Format: uuid
             */
            model_id: string;
            /** Model Name */
            model_name: string;
            /** Prints */
            prints: number;
            /** Revisions */
            revisions: number;
            /** Tags */
            tags: number;
        };
        /**
         * DemoState
         * @description What the strip above every page and the "Demo" marks go by.
         */
        DemoState: {
            /** Demo Data Loaded */
            demo_data_loaded: boolean;
            printer_source: components["schemas"]["PrinterSource"];
            /** Show Demo Marks */
            show_demo_marks: boolean;
        };
        /**
         * DescriptionChoice
         * @enum {string}
         */
        DescriptionChoice: "accept" | "reject" | "drop" | "undo";
        /**
         * DescriptionDecision
         * @description A text that the owner edits first is saved with "Edit" of the model, as his own.
         */
        DescriptionDecision: {
            decision: components["schemas"]["DescriptionChoice"];
        };
        /**
         * DescriptionOrigin
         * @description The description is a suggestion of AI that the owner accepted and hasn't edited since.
         */
        DescriptionOrigin: {
            /**
             * Accepted At
             * Format: date-time
             */
            accepted_at: string;
            /** Is Out Of Date */
            is_out_of_date: boolean;
            /** Proposal Id */
            proposal_id: string | null;
        };
        /**
         * DetailsForm
         * @description The form "Edit", saved completely or not at all.
         */
        DetailsForm: {
            /** Basis */
            basis: string;
            /** Collections */
            collections: string[];
            /** Creator */
            creator: string | null;
            /** Description */
            description: string | null;
            /** Licence */
            licence: string | null;
            /** Link */
            link?: string | null;
            /** Name */
            name: string;
            /** Notes */
            notes: string | null;
            /** Other Names */
            other_names: string[];
            /** Tags */
            tags: string[];
        };
        /**
         * DetectionBlock
         * @description Why detection can't be on, or doesn't check, for a source. Codes of a refusal too.
         * @enum {string}
         */
        DetectionBlock: "trial_needed" | "ai_off" | "not_set_up" | "no_picture_model" | "test_failed" | "no_camera" | "no_printer";
        /**
         * DetectionKind
         * @enum {string}
         */
        DetectionKind: "loose_strands" | "lifted_corner" | "part_moved";
        /**
         * DetectionModel
         * @description The model that reads the pictures of the owner's own prints.
         */
        DetectionModel: {
            /** Changed Since Trial */
            changed_since_trial: boolean;
            /** Name */
            name: string | null;
            /** Node Name */
            node_name: string;
            /** Not Checking Since */
            not_checking_since: string | null;
            state: components["schemas"]["AiState"];
        };
        /** DetectionOut */
        DetectionOut: {
            /** Attempts */
            attempts: components["schemas"]["CoverageOut"][];
            /** Enabled */
            enabled: boolean;
            model_state: components["schemas"]["AiState"];
            /** Sample */
            sample: boolean;
        };
        /** DetectionPage */
        DetectionPage: {
            /** Earlier Prints */
            earlier_prints: components["schemas"]["CheckedPrint"][];
            /** Expected Sizes */
            expected_sizes: {
                [key: string]: number;
            };
            model: components["schemas"]["DetectionModel"];
            recent_pictures: components["schemas"]["KeptPictures"];
            settings: components["schemas"]["DetectionSettingsOut"];
            source: components["schemas"]["DetectionSource"] | null;
            /** Switches */
            switches: components["schemas"]["DetectionSwitchOut"][];
            this_print: components["schemas"]["CheckedPrint"] | null;
            trial: components["schemas"]["TrialNote"] | null;
        };
        /**
         * DetectionSaid
         * @enum {string}
         */
        DetectionSaid: "other_problem" | "too_short" | "nothing_checked" | "partly_checked" | "nothing_wrong";
        /** DetectionSettingsOut */
        DetectionSettingsOut: {
            /** Keep Recent S */
            keep_recent_s: number;
            /** Persistence S */
            persistence_s: number;
            sensitivity: components["schemas"]["Sensitivity"];
            /** Version */
            version: number;
        };
        /** DetectionSettingsUpdate */
        DetectionSettingsUpdate: {
            /** Keep Recent S */
            keep_recent_s: number;
            /** Persistence S */
            persistence_s: number;
            sensitivity: components["schemas"]["Sensitivity"];
            /** Version */
            version: number;
        };
        /**
         * DetectionSource
         * @enum {string}
         */
        DetectionSource: "demo" | "own";
        /** DetectionSwitchOut */
        DetectionSwitchOut: {
            blocked_by: components["schemas"]["DetectionBlock"] | null;
            /** Changed At */
            changed_at: string | null;
            /** Is On */
            is_on: boolean;
            source: components["schemas"]["DetectionSource"];
            /** Version */
            version: number;
        };
        /** DetectionSwitchUpdate */
        DetectionSwitchUpdate: {
            /** Is On */
            is_on: boolean;
            sensitivity?: components["schemas"]["Sensitivity"] | null;
            source: components["schemas"]["DetectionSource"];
            /** Version */
            version: number;
        };
        /**
         * DetectionTry
         * @description What "Try again" gave. It adds no expected picture.
         *
         *     Neither checked nor a ``reason``: the print is paused or not printing yet, so nothing is due.
         */
        DetectionTry: {
            reason: components["schemas"]["MissReason"] | null;
            /** Was Checked */
            was_checked: boolean;
        };
        /**
         * Device
         * @enum {string}
         */
        Device: "computer" | "phone";
        /** Difference */
        Difference: {
            /** Amount */
            amount?: string | null;
            code: components["schemas"]["DifferenceCode"];
            unit?: components["schemas"]["DifferenceUnit"] | null;
        };
        /**
         * DifferenceCode
         * @description The second one compared with the first.
         * @enum {string}
         */
        DifferenceCode: "same" | "different" | "cant_compare" | "taller" | "shorter" | "wider" | "narrower" | "deeper" | "less_deep" | "more" | "less" | "longer" | "less_long";
        /**
         * DifferenceUnit
         * @enum {string}
         */
        DifferenceUnit: "mm" | "g" | "s";
        /** DiscardedOut */
        DiscardedOut: {
            /** Ids */
            ids: string[];
            /**
             * Undo Until
             * Format: date-time
             */
            undo_until: string;
        };
        /** DiskStateOut */
        DiskStateOut: {
            /** Can Reach Files */
            can_reach_files: boolean;
            /** Can Save */
            can_save: boolean;
            /** Files Lost At */
            files_lost_at: string | null;
            /** Free Bytes */
            free_bytes: number | null;
            /** Has Room For Files */
            has_room_for_files: boolean;
            /** Has Room For Previews */
            has_room_for_previews: boolean;
            /** Is Low */
            is_low: boolean;
        };
        /**
         * Done
         * @description The change is stored; read the model again for the new state.
         *
         *     ``event_id`` is what Undo takes. It is null when nothing had to change, and for changes whose
         *     route doesn't offer it.
         */
        Done: {
            /** Event Id */
            event_id?: string | null;
            /**
             * Id
             * Format: uuid
             */
            id: string;
        };
        /**
         * DoneSeveral
         * @description One new entry per undone one; sending these puts everything back.
         */
        DoneSeveral: {
            /** Event Ids */
            event_ids: string[];
        };
        /**
         * DraftChangeIn
         * @description Only the fields that changed. ``clear`` names those that the app fills in again.
         */
        DraftChangeIn: {
            changes: components["schemas"]["ImportDraft"];
            /**
             * Clear
             * @default []
             */
            clear: string[];
            /** Version */
            version: number;
        };
        /** DraftFileOut */
        DraftFileOut: {
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Is Printable */
            is_printable: boolean;
            /** Name */
            name: string;
            /** Problem Code */
            problem_code: string | null;
            /** Same As */
            same_as: string | null;
            state: components["schemas"]["ShownStatus"];
            /** Type */
            type: string;
        };
        /**
         * DraftPartIn
         * @description One part of the parts step.
         */
        DraftPartIn: {
            /** Existing Part Id */
            existing_part_id?: string | null;
            kind?: components["schemas"]["PartKind"] | null;
            /** Name */
            name: string;
            /** Object Keys */
            object_keys: string[];
            /** Quantity */
            quantity?: number | null;
        };
        /**
         * DraftPurpose
         * @enum {string}
         */
        DraftPurpose: "files" | "revision" | "shape" | "attach";
        /**
         * EmptyBecause
         * @description Why no grams are filled in.
         * @enum {string}
         */
        EmptyBecause: "estimate_old" | "not_confirmed" | "changed_during_print" | "other_result" | "none";
        /**
         * EndView
         * @description When a print ended. ``earliest_at`` None: nobody knows the end of a print logged by hand.
         */
        EndView: {
            /** Earliest At */
            earliest_at: string | null;
            /** Ended By */
            ended_by: string | null;
            /** Is Seen */
            is_seen: boolean;
        };
        /**
         * EntryKind
         * @enum {string}
         */
        EntryKind: "usage" | "receipt" | "disposal" | "correction";
        /**
         * EstimateChoice
         * @enum {string}
         */
        EstimateChoice: "slicer" | "entered" | "none";
        /** EstimateConflictOut */
        EstimateConflictOut: {
            /**
             * Kind
             * @enum {string}
             */
            kind: "plate_total" | "duration";
            /** Values */
            values: components["schemas"]["ConflictValueOut"][];
        };
        /**
         * EstimatedGrams
         * @description Figures that count, added up. An unknown one is never 0.
         */
        EstimatedGrams: {
            /** Is Complete */
            is_complete: boolean;
            /** Known G */
            known_g: string | null;
        };
        /** @enum {string} */
        EstimateOrigin: "project_3mf" | "sliced_3mf" | "gcode" | "typed" | "last_print";
        /** EstimateOut */
        EstimateOut: {
            /** Channels */
            channels: components["schemas"]["ChannelOut"][];
            /** Conflicts */
            conflicts: components["schemas"]["EstimateConflictOut"][];
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Current */
            current: boolean;
            /** Duration S */
            duration_s: number | null;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            place: components["schemas"]["FiguresPlace"] | null;
            source: components["schemas"]["Provenance"];
            state: components["schemas"]["EstimateState"] | null;
            /** Total Grams */
            total_grams: string | null;
        };
        /**
         * EstimateState
         * @description Worked out at every read. Only a current estimate is planned, reserved or added up.
         * @enum {string}
         */
        EstimateState: "current" | "old" | "not_confirmed" | "couldnt_compare" | "incomplete";
        /**
         * EstimateVerdictOut
         * @description The state of figures, and why. Rows are codes, in the order of "What is compared".
         */
        EstimateVerdictOut: {
            by_date: components["schemas"]["DateNoteOut"] | null;
            /** Differences */
            differences: components["schemas"]["ComparedValueOut"][];
            /** Has Project */
            has_project: boolean;
            /** Missing In Both */
            missing_in_both: string[];
            /** Not Checked */
            not_checked: string[];
            /** Not Compared */
            not_compared: string[];
            /** Reason */
            reason: string | null;
            /** Shape Reading */
            shape_reading: string;
            state: components["schemas"]["EstimateState"];
        };
        /** FactGroup[FilamentFacts] */
        FactGroup_FilamentFacts_: {
            state: components["schemas"]["FactState"];
            value: components["schemas"]["FilamentFacts"] | null;
        };
        /** FactGroup[FileFacts] */
        FactGroup_FileFacts_: {
            state: components["schemas"]["FactState"];
            value: components["schemas"]["FileFacts"] | null;
        };
        /** FactGroup[PlanFacts] */
        FactGroup_PlanFacts_: {
            state: components["schemas"]["FactState"];
            value: components["schemas"]["PlanFacts"] | null;
        };
        /** FactGroup[PrintFacts] */
        FactGroup_PrintFacts_: {
            state: components["schemas"]["FactState"];
            value: components["schemas"]["PrintFacts"] | null;
        };
        /**
         * FactState
         * @enum {string}
         */
        FactState: "ready" | "unavailable";
        /** FavouriteState */
        FavouriteState: {
            /** Favourite */
            favourite: boolean;
        };
        /**
         * Feature
         * @enum {string}
         */
        Feature: "ask" | "tags" | "summaries" | "detection";
        /** FieldProblem */
        FieldProblem: {
            /** Field */
            field: string;
            /** Message */
            message: string;
        };
        /** FigureChannelOut */
        FigureChannelOut: {
            /** Channel */
            channel: number;
            /** Colour Hex */
            colour_hex: string | null;
            /** Colour Name */
            colour_name: string | null;
            /** Grams */
            grams: string | null;
            /** Material */
            material: string | null;
        };
        /** FiguresChoiceOut */
        FiguresChoiceOut: {
            /**
             * New Id
             * Format: uuid
             */
            new_id: string;
            /** Reason */
            reason: string;
            /**
             * There Id
             * Format: uuid
             */
            there_id: string;
        };
        /**
         * FigureSetOut
         * @description One set of figures of a plate, whether it counts or not.
         */
        FigureSetOut: {
            /** Asks Shape */
            asks_shape: boolean;
            /** Channels */
            channels: components["schemas"]["FigureChannelOut"][];
            /** Colour Change Waste */
            colour_change_waste: "probably_missing" | null;
            /** Conflicts */
            conflicts: components["schemas"]["EstimateConflictOut"][];
            /** Duration S */
            duration_s: number | null;
            /** Is Confirmed */
            is_confirmed: boolean;
            /** More File Ids */
            more_file_ids: string[];
            /** Not Used */
            not_used: number[];
            /** Outcome Key */
            outcome_key: string;
            /** Shape Not Checked */
            shape_not_checked: boolean;
            summary: components["schemas"]["FigureSummaryOut"];
            /** Total Grams */
            total_grams: string | null;
            verdict: components["schemas"]["EstimateVerdictOut"];
        };
        /**
         * FiguresOut
         * @description What a plate has, or gets. Null grams or time: unknown.
         */
        FiguresOut: {
            /** Channels */
            channels: components["schemas"]["ChannelOut"][];
            /** Duration S */
            duration_s: number | null;
            state: components["schemas"]["EstimateState"];
            /** Total Grams */
            total_grams: string | null;
        };
        /** @enum {string} */
        FiguresPlace: "in_use" | "beside" | "history";
        /** FigureSummaryOut */
        FigureSummaryOut: {
            /**
             * Estimate Id
             * Format: uuid
             */
            estimate_id: string;
            /** For Filaments */
            for_filaments: components["schemas"]["FilamentChoiceModel"][] | null;
            /** Model File Id */
            model_file_id: string | null;
            origin: components["schemas"]["EstimateOrigin"];
            place: components["schemas"]["FiguresPlace"];
            state: components["schemas"]["EstimateState"];
            /** Waits For Revision Id */
            waits_for_revision_id: string | null;
        };
        /**
         * Filament
         * @description A filament that a part or a model needs. A value that nobody knows is None.
         */
        Filament: {
            /** Colour Hex */
            colour_hex?: string | null;
            /** Colour Name */
            colour_name: string | null;
            /** Material */
            material: string | null;
        };
        /** FilamentChoiceModel */
        FilamentChoiceModel: {
            /** Colour Name */
            colour_name?: string | null;
            /** Material */
            material?: string | null;
        };
        /** FilamentFacts */
        FilamentFacts: {
            grams: components["schemas"]["NeededGrams"];
            on_hand: components["schemas"]["MaterialVerdict"];
        };
        /**
         * FilamentLeft
         * @description What the weights of a new spool give. Null: unknown, or less than the empty spool.
         */
        FilamentLeft: {
            /** Net G */
            net_g: string | null;
        };
        /**
         * FilamentList
         * @description At most 500 spools; ``total`` is how many match.
         *
         *     ``counts_own_only``: as soon as there is a spool of the owner's own, every count and total
         *     leaves the samples out, and ``sample_spools`` says how many. The rows keep them.
         */
        FilamentList: {
            choices: components["schemas"]["ListChoices"];
            /** Counts Own Only */
            counts_own_only: boolean;
            free_total: components["schemas"]["ListTotal"] | null;
            /** In The Way */
            in_the_way: components["schemas"]["PrintInTheWay"][];
            /** Items */
            items: components["schemas"]["SpoolRow"][];
            /** Matching */
            matching: number;
            /** Matching Samples */
            matching_samples: number;
            /** Sample Spools */
            sample_spools: number;
            /** Spools In Use */
            spools_in_use: number;
            /** Total */
            total: number;
            /** Used Up */
            used_up: components["schemas"]["UsedUpRow"][];
            /** Used Up Count */
            used_up_count: number;
        };
        /** FilamentNameIn */
        FilamentNameIn: {
            /** Channel */
            channel: number;
            /** Colour Hex */
            colour_hex?: string | null;
            /** Colour Name */
            colour_name?: string | null;
            /** Grams */
            grams?: null;
            /** Material */
            material?: string | null;
        };
        /** FilamentNamesIn */
        FilamentNamesIn: {
            /** Channels */
            channels: components["schemas"]["FilamentNameIn"][];
        };
        /** Comparison */
        filamentry__ai__answers__Comparison: {
            /**
             * Model Id
             * Format: uuid
             */
            model_id: string;
            /** Model Name */
            model_name: string;
            /** Part Name */
            part_name: string | null;
            /** Revisions */
            revisions: components["schemas"]["RevisionComparison"][];
        };
        /** Shortfall */
        filamentry__ai__answers__Shortfall: {
            /** After Other Plates */
            after_other_plates: boolean;
            /** Available G */
            available_g: string | null;
            /** Best Spool */
            best_spool: string | null;
            /** Channel */
            channel: number;
            /** Colour Name */
            colour_name: string | null;
            /** Material */
            material: string;
            /**
             * Needed G
             * Format: decimal
             * @example 12.5
             */
            needed_g: string;
            /**
             * Plate Id
             * Format: uuid
             */
            plate_id: string;
            /** Plate Name */
            plate_name: string;
            /**
             * Shortfall G
             * Format: decimal
             * @example 12.5
             */
            shortfall_g: string;
        };
        /** SlotOut */
        filamentry__catalogue__schemas__SlotOut: {
            /** Channel */
            channel: number | null;
            content: components["schemas"]["SlotContent"];
            slot_kind: components["schemas"]["SlotKind"];
            spool: components["schemas"]["filamentry__planner__contracts__SpoolRef"] | null;
        };
        /** ComparedSide */
        filamentry__catalogue__schemas_model__ComparedSide: {
            estimate: components["schemas"]["EstimatedGrams"] | null;
            /** Is In Use */
            is_in_use: boolean;
            /** Label */
            label: string;
            last_good_print: components["schemas"]["PrintOut"] | null;
            material: components["schemas"]["MaterialOut"] | null;
            /**
             * Model Id
             * Format: uuid
             */
            model_id: string;
            /** Model Name */
            model_name: string;
            /** Note */
            note: string | null;
            /** Part Name */
            part_name: string | null;
            /** Print Time S */
            print_time_s: number | null;
            /** Reasons */
            reasons: components["schemas"]["FitReason"][];
            /**
             * Revision Id
             * Format: uuid
             */
            revision_id: string;
            size: components["schemas"]["SizeOut"];
            status: components["schemas"]["RevisionStatus"];
            /** Used G */
            used_g: string | null;
            /** View Stored File Id */
            view_stored_file_id: string | null;
        };
        /**
         * ReasonCode
         * @description Why something isn't possible now: the first reason that applies, in the order of D2.
         * @enum {string}
         */
        filamentry__catalogue__schemas_model__ReasonCode: "has_prints" | "printing_now" | "planned" | "last_revision" | "no_revision" | "no_file" | "archived" | "several_parts";
        /**
         * UndoRequest
         * @description ``also``: other entries of the same step, such as several prints that moved together.
         */
        filamentry__filament__schemas_actions__UndoRequest: {
            /**
             * Also
             * @default []
             */
            also: string[];
        };
        /**
         * UndoResult
         * @description ``event_ids`` are the entries of the undo, empty in a preview.
         */
        filamentry__filament__schemas_actions__UndoResult: {
            /** Amounts */
            amounts: components["schemas"]["UndoneAmount"][];
            /** Back In Slot */
            back_in_slot: components["schemas"]["BackInSlot"][];
            /** Event Ids */
            event_ids: string[];
        };
        /**
         * Choice
         * @description A value of a filter, with the number of spools it would leave.
         */
        filamentry__filament__schemas_list__Choice: {
            /** Count */
            count: number;
            /** Value */
            value: string;
        };
        /**
         * SlotOut
         * @description One place. ``in_use``: the printer says that this slot is active; look at the page's
         *     ``active_is_fresh`` for whether that is now or was then.
         *
         *     ``colour_note``: the colour that the printer reports there, when that is another one than the
         *     spool has and the owner didn't say yet that the spool is right.
         */
        filamentry__filament__schemas_slots__SlotOut: {
            amount: components["schemas"]["AmountOut"] | null;
            /** Channel */
            channel: number | null;
            /** Colour Note */
            colour_note: string | null;
            content: components["schemas"]["SlotContent"];
            /** In Use */
            in_use: boolean;
            /** Is Before Running Print */
            is_before_running_print: boolean;
            /** Since */
            since: string | null;
            /** Since Unknown */
            since_unknown: boolean;
            slot_kind: components["schemas"]["SlotKind"];
            spool: components["schemas"]["SpoolRefOut"] | null;
        };
        /**
         * FolderState
         * @description What the list of folders shows.
         * @enum {string}
         */
        filamentry__imports__folders__schemas__FolderState: "first_look" | "available" | "checking" | "paused" | "offline" | "empty" | "other_disk" | "part_offline" | "part_other_disk";
        /** NewPlaceIn */
        filamentry__imports__folders__schemas__NewPlaceIn: {
            /** Path */
            path: string;
        };
        /**
         * ReasonCode
         * @enum {string}
         */
        filamentry__imports__grouping__ReasonCode: "same_shape" | "same_name" | "shape_unknown" | "different_names" | "name_has_other_shape" | "matches_existing_part";
        /** NewPlaceIn */
        filamentry__imports__schemas__NewPlaceIn: {
            /**
             * Place Id
             * Format: uuid
             */
            place_id: string;
        };
        /**
         * QuestionOut
         * @description What the owner has to decide. Which fields are filled depends on ``kind``.
         */
        filamentry__imports__schemas__QuestionOut: {
            /**
             * Candidates
             * @default []
             */
            candidates: components["schemas"]["ProjectCandidateOut"][];
            /** First Part Name */
            first_part_name?: string | null;
            kind: components["schemas"]["QuestionKind"];
            /** Model Id */
            model_id?: string | null;
            /**
             * Part Ids
             * @default []
             */
            part_ids: string[];
            /**
             * Parts
             * @default []
             */
            parts: components["schemas"]["PartProposalOut"][];
            /** Plate Id */
            plate_id?: string | null;
            /**
             * Plates
             * @default []
             */
            plates: components["schemas"]["PlateChoiceOut"][];
            /** Project Id */
            project_id?: string | null;
        };
        /**
         * QuestionOut
         * @description One question. ``is_required`` False: the file can be added without an answer.
         */
        filamentry__imports__schemas_adding__QuestionOut: {
            /**
             * Choices
             * @default []
             */
            choices: components["schemas"]["ChoiceOut"][];
            code: components["schemas"]["QuestionCode"];
            /**
             * Files
             * @default []
             */
            files: components["schemas"]["SlicedFileRowOut"][];
            /** Here File Id */
            here_file_id?: string | null;
            /** Is Required */
            is_required: boolean;
            /**
             * Plates
             * @default []
             */
            plates: string[];
            /**
             * Shapes
             * @default []
             */
            shapes: components["schemas"]["ShapeRowOut"][];
            suggested?: components["schemas"]["BelongsTo"] | null;
        };
        /**
         * FolderState
         * @enum {string}
         */
        filamentry__imports__watched_disk__FolderState: "not_scanned" | "available" | "unavailable" | "other_disk" | "checking";
        /**
         * Choice
         * @description One choice of a filter. ``value`` is what the query takes: a name, an ID or a code.
         */
        filamentry__library__contracts_browse__Choice: {
            /** Count */
            count: number;
            /** Label */
            label: string;
            /** Value */
            value: string;
        };
        /**
         * SourceKind
         * @enum {string}
         */
        filamentry__library__contracts_browse__SourceKind: "own_design" | "web_link" | "file_only" | "unknown";
        /** ComparedSide */
        filamentry__library__schemas__ComparedSide: {
            fit: components["schemas"]["FitResult"];
            /** Fit Note */
            fit_note: string | null;
            /** Label */
            label: string;
            /** Materials */
            materials: string[];
            /** Notes */
            notes: string | null;
            /** Part Name */
            part_name: string | null;
            /** Prints */
            prints: components["schemas"]["PrintOut"][];
            /**
             * Revision Id
             * Format: uuid
             */
            revision_id: string;
            size_mm: components["schemas"]["Size"] | null;
        };
        /** Comparison */
        filamentry__library__schemas__Comparison: {
            first: components["schemas"]["filamentry__library__schemas__ComparedSide"];
            second: components["schemas"]["filamentry__library__schemas__ComparedSide"];
            size_difference_mm: components["schemas"]["Size"] | null;
        };
        /**
         * Shortfall
         * @description The first plate that fails. ``spool`` None: there is no spool of this filament.
         */
        filamentry__planner__contracts__Shortfall: {
            /**
             * At Least
             * @default false
             */
            at_least: boolean;
            /** Colour Name */
            colour_name: string | null;
            /** Copy */
            copy?: number | null;
            /** Material */
            material: string | null;
            /**
             * Needed G
             * Format: decimal
             * @example 12.5
             */
            needed_g: string;
            plate: components["schemas"]["PlateRef"] | null;
            /** Short G */
            short_g?: string | null;
            spool?: components["schemas"]["filamentry__planner__contracts__SpoolRef"] | null;
        };
        /** SpoolRef */
        filamentry__planner__contracts__SpoolRef: {
            /** Code */
            code: string | null;
            /** Label */
            label: string;
            /**
             * Spool Id
             * Format: uuid
             */
            spool_id: string;
        };
        /**
         * SourceKind
         * @enum {string}
         */
        filamentry__printer__contracts__SourceKind: "off" | "demo" | "own";
        /** SpoolRef */
        filamentry__printer__result_contracts__SpoolRef: {
            /** Code */
            code: string | null;
            /** Colour Hex */
            colour_hex: string | null;
            /** Colour Name */
            colour_name: string | null;
            /** Label */
            label: string;
            /** Material */
            material: string;
            /**
             * Spool Id
             * Format: uuid
             */
            spool_id: string;
        };
        /** UndoRequest */
        filamentry__printer__schemas__UndoRequest: {
            /**
             * Undo Id
             * Format: uuid
             */
            undo_id: string;
        };
        /**
         * UndoResult
         * @description The prints that are as they were again.
         */
        filamentry__printer__schemas__UndoResult: {
            /** Attempt Ids */
            attempt_ids: string[];
        };
        /**
         * FilamentSlots
         * @description The slots of the printer that is followed, and the spool holder. Send ``printer_id`` back
         *     with a change.
         *
         *     ``now`` is the present for slot changes: the furthest moment of the recorded demo, else the real
         *     time. ``active_channel`` null: nobody knows which slot is in use. ``active_seen_at`` is when
         *     the printer last said something about its slots.
         */
        FilamentSlots: {
            /** Active Channel */
            active_channel: number | null;
            /** Active Is Fresh */
            active_is_fresh: boolean;
            /** Active Seen At */
            active_seen_at: string | null;
            /** Has Unreported Slots */
            has_unreported_slots: boolean;
            holder: components["schemas"]["filamentry__filament__schemas_slots__SlotOut"];
            /**
             * Now
             * Format: date-time
             */
            now: string;
            /**
             * Printer Id
             * Format: uuid
             */
            printer_id: string;
            /** Slots */
            slots: components["schemas"]["filamentry__filament__schemas_slots__SlotOut"][];
            source: components["schemas"]["filamentry__printer__contracts__SourceKind"];
        };
        /** FileFacts */
        FileFacts: {
            /** Folder Offline Since */
            folder_offline_since: string | null;
            /** Is Being Added */
            is_being_added: boolean;
        };
        /**
         * FileForPlateIn
         * @description The plate of one sliced file, or of one plate in it.
         */
        FileForPlateIn: {
            /**
             * Contents
             * @default []
             */
            contents: components["schemas"]["PlateCopiesIn"][];
            /**
             * Import Id
             * Format: uuid
             */
            import_id: string;
            /** Plate */
            plate?: string | null;
            role: components["schemas"]["FileRoleHere"];
            /** Sliced Plate */
            sliced_plate?: string | null;
        };
        /** FileInGroupOut */
        FileInGroupOut: {
            /** File Name */
            file_name: string;
            /** Part Name */
            part_name: string | null;
            /** Path */
            path: string;
            /** Revision Number */
            revision_number: number | null;
            role: components["schemas"]["FileInGroupRole"];
            /** Roles */
            roles: components["schemas"]["FileInGroupRole"][];
            /** Same As */
            same_as: string | null;
            /** Size Bytes */
            size_bytes: number;
        };
        /**
         * FileInGroupRole
         * @description "What are these files?" (B92).
         * @enum {string}
         */
        FileInGroupRole: "part" | "revision" | "revision_in_use" | "plates" | "figures" | "goes_along" | "separate" | "leave_out";
        /**
         * FileKind
         * @description What the page shows a file as, from its name; what it holds was decided when it was read.
         * @enum {string}
         */
        FileKind: "3mf" | "gcode_3mf" | "gcode" | "stl" | "picture" | "picture_without_view" | "other";
        /**
         * FileOnItsWayOut
         * @description A file that goes with the import: its sliced file, or a photo, note or CAD file.
         */
        FileOnItsWayOut: {
            /** File Name */
            file_name: string;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Role */
            role: string;
            /** Size Bytes */
            size_bytes: number;
            status: components["schemas"]["ShownStatus"];
        };
        /** FileOut */
        FileOut: {
            /** Display Name */
            display_name: string;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Missing Since */
            missing_since: string | null;
            /** Parse Problem */
            parse_problem: string | null;
            /** Revision Id */
            revision_id: string | null;
            role: components["schemas"]["FileRole"];
            /** Sha256 */
            sha256: string;
            /** Size Bytes */
            size_bytes: number;
            size_mm: components["schemas"]["Size"] | null;
            /**
             * Stored File Id
             * Format: uuid
             */
            stored_file_id: string;
            /** Unit */
            unit: string | null;
            unit_provenance: components["schemas"]["Provenance"] | null;
        };
        /**
         * FileRole
         * @enum {string}
         */
        FileRole: "model" | "cad_source" | "image" | "document" | "other";
        /** FileRoleChoiceIn */
        FileRoleChoiceIn: {
            /** Part Name */
            part_name?: string | null;
            /** Path */
            path: string;
            /** Revision Number */
            revision_number?: number | null;
            role: components["schemas"]["FileInGroupRole"];
        };
        /**
         * FileRoleHere
         * @description What one sliced file of a drop is for.
         * @enum {string}
         */
        FileRoleHere: "plate" | "new_plate" | "leave_out";
        /** FileRow */
        FileRow: {
            /**
             * Added At
             * Format: date-time
             */
            added_at: string;
            /** Can Print Or Slice */
            can_print_or_slice: boolean;
            /** Folder Offline Since */
            folder_offline_since: string | null;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Is Cover */
            is_cover: boolean;
            kind: components["schemas"]["FileKind"];
            /** Missing Since */
            missing_since: string | null;
            /** Name */
            name: string;
            /** Part Name */
            part_name: string | null;
            /** Problem */
            problem: string | null;
            /** Project Of */
            project_of: components["schemas"]["ProjectOfPlate"][];
            /** Revision Id */
            revision_id: string | null;
            /** Revision Label */
            revision_label: string | null;
            /** Same File */
            same_file: components["schemas"]["SameFile"][];
            /** Size Bytes */
            size_bytes: number;
            state: components["schemas"]["FileState"];
            /**
             * Stored File Id
             * Format: uuid
             */
            stored_file_id: string;
            /** Watched Path */
            watched_path: string | null;
        };
        /**
         * FileState
         * @enum {string}
         */
        FileState: "ready" | "missing" | "not_read";
        /**
         * FilledInOut
         * @description What the app fills in while the owner hasn't touched it.
         */
        FilledInOut: {
            /** Collection */
            collection: string | null;
            /** Creator */
            creator: string | null;
            /** Description */
            description: string | null;
            /** Licence */
            licence: string | null;
            /** Name */
            name: string;
            /** Source Url */
            source_url: string | null;
            /** Suggested Tags */
            suggested_tags: string[];
        };
        /**
         * FilterChoices
         * @description Every choice of the library's own filters. What gives nothing is there with 0.
         */
        FilterChoices: {
            /** Collections */
            collections: components["schemas"]["filamentry__library__contracts_browse__Choice"][];
            /** Colours */
            colours: components["schemas"]["filamentry__library__contracts_browse__Choice"][];
            /** Creators */
            creators: components["schemas"]["filamentry__library__contracts_browse__Choice"][];
            /** Fits */
            fits: components["schemas"]["filamentry__library__contracts_browse__Choice"][];
            /** Last Results */
            last_results: components["schemas"]["filamentry__library__contracts_browse__Choice"][];
            /** Licence Groups */
            licence_groups: components["schemas"]["filamentry__library__contracts_browse__Choice"][];
            /** Materials */
            materials: components["schemas"]["filamentry__library__contracts_browse__Choice"][];
            /** Part Counts */
            part_counts: components["schemas"]["filamentry__library__contracts_browse__Choice"][];
            /** Printed Within */
            printed_within: components["schemas"]["filamentry__library__contracts_browse__Choice"][];
            /** Printers */
            printers: components["schemas"]["filamentry__library__contracts_browse__Choice"][];
            /** Sizes */
            sizes: components["schemas"]["filamentry__library__contracts_browse__Choice"][];
            /** Source Kinds */
            source_kinds: components["schemas"]["filamentry__library__contracts_browse__Choice"][];
            /** Tags */
            tags: components["schemas"]["filamentry__library__contracts_browse__Choice"][];
            /** Total */
            total: number;
        };
        /** FiltersRequest */
        FiltersRequest: {
            library_filter?: components["schemas"]["LibraryFilter"] | null;
            plate_filter?: components["schemas"]["PlateFilter"] | null;
        };
        /**
         * FirstLookAddIn
         * @description "Add 9 models", or "Not now" when there are no groups. Checks start then.
         */
        FirstLookAddIn: {
            /**
             * Groups
             * @default []
             */
            groups: string[];
            /** Version */
            version: number;
        };
        /** FirstLookChoicesIn */
        FirstLookChoicesIn: {
            /** Collection */
            collection?: string | null;
            /**
             * Groups
             * @default []
             */
            groups: components["schemas"]["GroupChoiceIn"][];
            /** Version */
            version: number;
        };
        /** FirstLookGroupOut */
        FirstLookGroupOut: {
            /** Files */
            files: components["schemas"]["FileInGroupOut"][];
            /** Is Ticked */
            is_ticked: boolean;
            /** Key */
            key: string;
            /** Name */
            name: string;
            /** Reasons */
            reasons: string[];
            standing: components["schemas"]["GroupStanding"];
        };
        /** FirstLookOut */
        FirstLookOut: {
            /** Collection */
            collection: string | null;
            /** Files Read */
            files_read: number;
            /** Files Total */
            files_total: number | null;
            /**
             * Folder Id
             * Format: uuid
             */
            folder_id: string;
            groups: components["schemas"]["Page_FirstLookGroupOut_"];
            /** Other Files */
            other_files: number;
            /** Ready To Add */
            ready_to_add: number;
            state: components["schemas"]["FirstLookState"];
            /** Version */
            version: number;
        };
        /**
         * FirstLookState
         * @enum {string}
         */
        FirstLookState: "reading" | "waiting" | "adding" | "done";
        /**
         * FitAnswer
         * @description What was saved with "Did it fit?", also while the answer is "Not checked".
         */
        FitAnswer: {
            /** Attempt Id */
            attempt_id: string | null;
            /** Note */
            note: string | null;
            /**
             * Noted On
             * Format: date
             */
            noted_on: string;
            /** Other Reason */
            other_reason: string | null;
            /** Reasons */
            reasons: components["schemas"]["FitReason"][];
            verdict: components["schemas"]["FitResult"];
        };
        /** FitCreate */
        FitCreate: {
            /** Attempt Id */
            attempt_id?: string | null;
            /** Note */
            note?: string | null;
            /** Noted On */
            noted_on?: string | null;
            verdict: components["schemas"]["FitResult"];
        };
        /**
         * FitForm
         * @description "Did it fit?" With "Not checked" everything else is ignored, and stays as it was stored.
         */
        FitForm: {
            /** Attempt Id */
            attempt_id?: string | null;
            measured_mm?: components["schemas"]["MeasuredSides-Input"] | null;
            /** Note */
            note?: string | null;
            /** Noted On */
            noted_on?: string | null;
            /** Other Reason */
            other_reason?: string | null;
            /**
             * Reasons
             * @default []
             */
            reasons: components["schemas"]["FitReason"][];
            /**
             * Use Now
             * @default false
             */
            use_now: boolean;
            verdict: components["schemas"]["FitResult"];
            /** Version */
            version: number;
        };
        /** FitOut */
        FitOut: {
            /** Attempt Id */
            attempt_id: string | null;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Note */
            note: string | null;
            /**
             * Noted On
             * Format: date
             */
            noted_on: string;
            verdict: components["schemas"]["FitResult"];
        };
        /**
         * FitReason
         * @description What was wrong. Too tight and too loose exclude each other.
         * @enum {string}
         */
        FitReason: "too_tight" | "too_loose" | "something_else";
        /**
         * FitResult
         * @description The owner's latest verdict on a revision. A confirmed fit can outrank a newer revision.
         * @enum {string}
         */
        FitResult: "untested" | "fit_confirmed" | "poor_fit" | "failed";
        /** FitRow */
        FitRow: {
            model: components["schemas"]["ModelRow"];
            verdict: components["schemas"]["MaterialVerdict"];
        };
        /**
         * FitsAnswer
         * @description Every model that passes the other filters stands in one of the three.
         */
        FitsAnswer: {
            /** Cannot Judge */
            cannot_judge: components["schemas"]["FitRow"][];
            /** Does Not Fit */
            does_not_fit: components["schemas"]["FitRow"][];
            /** Fits */
            fits: components["schemas"]["FitRow"][];
        };
        /**
         * FitState
         * @description Every model has exactly one of these.
         * @enum {string}
         */
        FitState: "fits" | "poor_or_failed" | "not_checked";
        /** FoldedRequest */
        FoldedRequest: {
            /** Is Folded */
            is_folded: boolean;
        };
        /** FolderAnswerIn */
        FolderAnswerIn: {
            /**
             * Answer
             * @enum {string}
             */
            answer: "use_this_disk" | "really_empty" | "gone_for_good";
            /**
             * Question Id
             * Format: uuid
             */
            question_id: string;
        };
        /** FolderFileOut */
        FolderFileOut: {
            /** File Name */
            file_name: string;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Import Id */
            import_id: string | null;
            /** Model Id */
            model_id: string | null;
            /** Path */
            path: string;
            /**
             * Seen At
             * Format: date-time
             */
            seen_at: string;
        };
        /** FolderOut */
        FolderOut: {
            /** Collection */
            collection: string | null;
            /** Files Checked */
            files_checked: number | null;
            /** Files To Check */
            files_to_check: number | null;
            first_look: components["schemas"]["FirstLookState"] | null;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            interval: components["schemas"]["CheckInterval"];
            /** Is Demo */
            is_demo: boolean;
            /** Is Paused */
            is_paused: boolean;
            /** Last Good Check At */
            last_good_check_at: string | null;
            /** Left Out Files */
            left_out_files: number;
            /** Missing Files */
            missing_files: number;
            /** Models */
            models: number;
            /** Name */
            name: string;
            /** New Files */
            new_files: number;
            /** Next Check At */
            next_check_at: string | null;
            /** Other Files */
            other_files: number;
            /** Path */
            path: string;
            /** Questions */
            questions: components["schemas"]["FolderQuestionOut"][];
            /** Skipped Links */
            skipped_links: string[];
            state: components["schemas"]["filamentry__imports__folders__schemas__FolderState"];
            /** Version */
            version: number;
        };
        /**
         * FolderQuestionOut
         * @description About the folder itself, or about a share inside it.
         */
        FolderQuestionOut: {
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /**
             * Kind
             * @enum {string}
             */
            kind: "other_disk" | "empty" | "gone" | "unreachable";
            /** Last Good Check At */
            last_good_check_at: string | null;
            /** Subfolder */
            subfolder: string | null;
        };
        /** FolderTreeOut */
        FolderTreeOut: {
            /** Entries */
            entries: components["schemas"]["TreeEntryOut"][];
            /** Has Location */
            has_location: boolean;
        };
        /**
         * FormLine
         * @description One spool of the print. ``spool`` None: "Unknown spool".
         */
        FormLine: {
            /** Before G */
            before_g?: string | null;
            /** Channel */
            channel: number | null;
            empty_because?: components["schemas"]["EmptyBecause"] | null;
            /** Estimate G */
            estimate_g?: string | null;
            /** In Slot From */
            in_slot_from?: string | null;
            /** In Slot Until */
            in_slot_until?: string | null;
            origin?: components["schemas"]["GramsOrigin"] | null;
            question?: components["schemas"]["WeighingQuestion"] | null;
            /**
             * Shape Not Checked
             * @default false
             */
            shape_not_checked: boolean;
            spool: components["schemas"]["filamentry__printer__result_contracts__SpoolRef"] | null;
            /** Suggested G */
            suggested_g?: string | null;
            /** Together Estimate G */
            together_estimate_g?: string | null;
            /**
             * Waste Missing
             * @default false
             */
            waste_missing: boolean;
        };
        /**
         * FoundOut
         * @description What the file held. Unknown figures are counted, never added as zero. Null: none is known.
         */
        FoundOut: {
            /** Kind */
            kind: string;
            /** Known Duration S */
            known_duration_s: number | null;
            /** Known Grams */
            known_grams: string | null;
            /** Metadata */
            metadata: {
                [key: string]: string;
            };
            /** Plates */
            plates: number;
            /** Plates Without Duration */
            plates_without_duration: number;
            /** Plates Without Grams */
            plates_without_grams: number;
            /** Problems */
            problems: components["schemas"]["ParseProblemOut"][];
        };
        /**
         * FreeUnknownUntil
         * @enum {string}
         */
        FreeUnknownUntil: "print_ends" | "print_confirmed" | "weighed";
        /** FromAlertRequest */
        FromAlertRequest: {
            /**
             * Alert Id
             * Format: uuid
             */
            alert_id: string;
        };
        /** FromSavedPrintRequest */
        FromSavedPrintRequest: {
            /**
             * Saved Print Id
             * Format: uuid
             */
            saved_print_id: string;
        };
        /**
         * GramRow
         * @description One model, for its plate that needs the least of the chosen filament.
         */
        GramRow: {
            /** Colour Name */
            colour_name: string | null;
            estimate_state: components["schemas"]["EstimateState"] | null;
            /** Grams */
            grams: string | null;
            /** Material */
            material: string | null;
            model: components["schemas"]["ModelRow"];
            /** More Matching Plates */
            more_matching_plates: number;
            on_spools: components["schemas"]["MaterialVerdict"] | null;
            plate: components["schemas"]["PlateRef"] | null;
            /** Plates Total */
            plates_total: number;
            /** Reserve G */
            reserve_g: string | null;
            source: components["schemas"]["GramsSource"] | null;
            /** Waste Missing */
            waste_missing: boolean;
        };
        /**
         * GramsAnswer
         * @description The rows of "Filament needed". Only ``matches`` counts as a result.
         */
        GramsAnswer: {
            /** Matches */
            matches: components["schemas"]["GramRow"][];
            /** Material Unknown */
            material_unknown: components["schemas"]["GramRow"][];
            /** No Estimate */
            no_estimate: components["schemas"]["GramRow"][];
        };
        /**
         * GramsOrigin
         * @description Where the grams of a line come from.
         * @enum {string}
         */
        GramsOrigin: "slicer" | "measured" | "typed";
        /**
         * GramsSource
         * @description Where the grams of a plate come from, the best one first.
         * @enum {string}
         */
        GramsSource: "slicer" | "entered" | "last_print";
        /** GroupChoiceIn */
        GroupChoiceIn: {
            /** Files */
            files?: components["schemas"]["FileRoleChoiceIn"][] | null;
            /** Is Ticked */
            is_ticked?: boolean | null;
            /** Join With */
            join_with?: string | null;
            /** Key */
            key: string;
            /** Name */
            name?: string | null;
        };
        /** GroupModel */
        GroupModel: {
            /** Name */
            name: string;
            /** Paths */
            paths: string[];
        };
        /**
         * GroupStanding
         * @enum {string}
         */
        GroupStanding: "ready" | "needs_you" | "left_out" | "already_here" | "unsure";
        /**
         * Handling
         * @description What the owner did with the alert of a possible problem.
         * @enum {string}
         */
        Handling: "open" | "marked_as_seen" | "saw_it_too" | "looks_fine";
        /** HeaderLastPrint */
        HeaderLastPrint: {
            /** Alert Handled */
            alert_handled: boolean;
            /** End Seen */
            end_seen: boolean;
            /** First After At */
            first_after_at: string | null;
            /** Last Printing At */
            last_printing_at: string | null;
            /** Name */
            name: string | null;
            result: components["schemas"]["HeaderResult"];
        };
        /**
         * HeaderResult
         * @enum {string}
         */
        HeaderResult: "finished" | "failed" | "cancelled" | "unknown";
        /**
         * HeaderState
         * @description What the printer does now. ``unrecognised``: it sent a code that Filamentry doesn't know.
         * @enum {string}
         */
        HeaderState: "idle" | "preparing" | "printing" | "paused" | "unrecognised";
        /**
         * HeaderStatus
         * @description Facts for the printer status in the header (D1, "Header parts"). The page makes the words.
         */
        HeaderStatus: {
            /** Finish At */
            finish_at: string | null;
            /** Has Free Connection */
            has_free_connection: boolean;
            /** Is Demo */
            is_demo: boolean;
            /** Is Outdated */
            is_outdated: boolean;
            last_print: components["schemas"]["HeaderLastPrint"] | null;
            /** Last Status At */
            last_status_at: string | null;
            /**
             * Now
             * Format: date-time
             */
            now: string;
            /** Print Name */
            print_name: string | null;
            /** Printer Id */
            printer_id: string | null;
            /** Progress Pct */
            progress_pct: number | null;
            state: components["schemas"]["HeaderState"];
            /** Watching Paused */
            watching_paused: boolean;
            /** Watching Paused Until */
            watching_paused_until: string | null;
        };
        /** Health */
        Health: {
            /** Status */
            status: string;
        };
        /**
         * HealthOut
         * @description Without a row for the database: when it is away, this answer is a refusal (503).
         */
        HealthOut: {
            ai: components["schemas"]["LinkHealthOut"];
            /**
             * Checked At
             * Format: date-time
             */
            checked_at: string;
            /** Is All Well */
            is_all_well: boolean;
            /** Offline Folders */
            offline_folders: components["schemas"]["OfflineFolderOut"][];
            printer: components["schemas"]["LinkHealthOut"];
            /** Version */
            version: string;
            worker: components["schemas"]["WorkerHealthOut"];
        };
        /**
         * HeldAs
         * @enum {string}
         */
        HeldAs: "reservation" | "linked_estimate" | "whole_spool" | "unsplit_total";
        /**
         * HistoryKind
         * @description Every kind of line of H40.
         * @enum {string}
         */
        HistoryKind: "first_amount" | "weighed" | "rough_amount" | "number_was_wrong" | "weighed_not_counted" | "empty_weight_changed" | "threw_away" | "added" | "undone" | "print" | "print_open" | "print_corrected" | "print_moved" | "print_removed" | "print_put_back" | "print_taken_back" | "already_recorded";
        /**
         * HistoryLineOut
         * @description One line of what went on and off. ``change_g`` null: unknown, "0" is "No change".
         */
        HistoryLineOut: {
            /** Already Weighed */
            already_weighed: boolean;
            /** Attempt Id */
            attempt_id: string | null;
            /** Change G */
            change_g: string | null;
            /** Corrects Amount */
            corrects_amount: boolean;
            /** During Attempt Id */
            during_attempt_id: string | null;
            /** Gross G */
            gross_g: string | null;
            /** Happened At */
            happened_at: string | null;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Is Estimate */
            is_estimate: boolean;
            kind: components["schemas"]["HistoryKind"];
            /** Left G */
            left_g: string | null;
            /** Left Is At Most */
            left_is_at_most: boolean;
            not_counted: components["schemas"]["NotCountedReason"] | null;
            /** Note */
            note: string | null;
            other_spool?: components["schemas"]["SpoolRefOut"] | null;
            /** Previous Net G */
            previous_net_g: string | null;
            /** Previous Tare G */
            previous_tare_g: string | null;
            /** Print Label */
            print_label: string | null;
            /** Stated G */
            stated_g: string | null;
            /** Tare G */
            tare_g: string | null;
            /** Tare Is Guess */
            tare_is_guess: boolean;
            /** Undo Event Id */
            undo_event_id?: string | null;
            /** Used G */
            used_g: string | null;
            /** Waste Missing */
            waste_missing: boolean;
        };
        /**
         * HoldOut
         * @description One thing that keeps filament on a spool: a plate of the plan, or a print.
         *
         *     ``grams`` null: the whole spool. ``counts`` false: still listed until the print is confirmed,
         *     but a later weighing already saw the loss. ``other_spools``: where the same print is, or was,
         *     printing from.
         */
        HoldOut: {
            /** Channel */
            channel: number | null;
            /** Counts */
            counts: boolean;
            /** Estimate G */
            estimate_g: string | null;
            /** Grams */
            grams: string | null;
            held_as: components["schemas"]["HeldAs"];
            /** Is Certain */
            is_certain: boolean;
            /** Label */
            label: string | null;
            other_phase?: components["schemas"]["HoldPhase"] | null;
            /**
             * Other Spools
             * @default []
             */
            other_spools: components["schemas"]["SpoolRefOut"][];
            phase: components["schemas"]["HoldPhase"];
            /** Planned Run Id */
            planned_run_id: string | null;
            /** Print Id */
            print_id: string | null;
            result?: components["schemas"]["AttemptState"] | null;
            /** Started At */
            started_at?: string | null;
            /** Waste Missing */
            waste_missing: boolean;
        };
        /**
         * HoldPhase
         * @enum {string}
         */
        HoldPhase: "planned" | "on_another_spool" | "running" | "ended" | "grams_unknown" | "confirmed";
        /**
         * HourLineBody
         * @description Local times as "HH:MM". An end at or before the start is on the next day.
         */
        HourLineBody: {
            /** End */
            end: string;
            /** Start */
            start: string;
        };
        /**
         * HoursOwner
         * @enum {string}
         */
        HoursOwner: "owner" | "demo";
        /** ImportDetailOut */
        ImportDetailOut: {
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            device: components["schemas"]["Device"] | null;
            draft: components["schemas"]["ImportDraft"];
            /** File Name */
            file_name: string;
            filled_in: components["schemas"]["FilledInOut"];
            /** Finished At */
            finished_at: string | null;
            /** Folder Id */
            folder_id: string | null;
            found: components["schemas"]["FoundOut"] | null;
            /** Goes With */
            goes_with: components["schemas"]["FileOnItsWayOut"][];
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Is Demo */
            is_demo: boolean;
            /** Limit */
            limit: number | null;
            /** Measured */
            measured: number | null;
            /** Model Id */
            model_id: string | null;
            next_question: components["schemas"]["filamentry__imports__schemas_adding__QuestionOut"] | null;
            question: components["schemas"]["QuestionCode"] | null;
            /** Reason Code */
            reason_code: string | null;
            review: components["schemas"]["ReviewOut"] | null;
            /** Size Bytes */
            size_bytes: number | null;
            status: components["schemas"]["ShownStatus"];
            /**
             * Stored File Id
             * Format: uuid
             */
            stored_file_id: string;
            /** Version */
            version: number;
        };
        /**
         * ImportDraft
         * @description A field that isn't there was never touched, so the app fills it in from the file.
         *
         *     ``null`` or an empty text is what the owner made of it.
         */
        ImportDraft: {
            belongs_to?: components["schemas"]["BelongsTo"] | null;
            /** Collection */
            collection?: string | null;
            /** Creator */
            creator?: string | null;
            /** Description */
            description?: string | null;
            /**
             * Estimates
             * @default []
             */
            estimates: components["schemas"]["TypedEstimateIn"][];
            /**
             * Files
             * @default []
             */
            files: components["schemas"]["FileForPlateIn"][];
            /**
             * Keep Figures
             * @default []
             */
            keep_figures: string[];
            /**
             * Left Out Files
             * @default []
             */
            left_out_files: string[];
            /** Licence */
            licence?: string | null;
            /** Name */
            name?: string | null;
            /**
             * One Part
             * @default false
             */
            one_part: boolean;
            /**
             * Parts
             * @default []
             */
            parts: components["schemas"]["DraftPartIn"][];
            revision?: components["schemas"]["RevisionWords"] | null;
            shape_sliced?: components["schemas"]["ShapeAnswer"] | null;
            /**
             * Shapes
             * @default []
             */
            shapes: components["schemas"]["ShapeRoleIn"][];
            /** Source Url */
            source_url?: string | null;
            /**
             * Tags
             * @default []
             */
            tags: string[];
            /**
             * Ticks
             * @default []
             */
            ticks: string[];
            /** Unit */
            unit?: ("mm" | "inch" | "m") | null;
            /**
             * Use New Figures
             * @default []
             */
            use_new_figures: string[];
            which_project?: components["schemas"]["ProjectChoice"] | null;
        };
        /** ImportIdsIn */
        ImportIdsIn: {
            /** Ids */
            ids: string[];
        };
        /** ImportListOut */
        ImportListOut: {
            /** Checker Seen At */
            checker_seen_at: string | null;
            counts: components["schemas"]["StatusCounts"];
            /** Items */
            items: components["schemas"]["ImportRowOut"][];
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
            /** Total */
            total: number;
            /** Waiting */
            waiting: number;
        };
        /** ImportOut */
        ImportOut: {
            /**
             * Batch Id
             * Format: uuid
             */
            batch_id: string;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Duplicate Of Id */
            duplicate_of_id: string | null;
            /** File Name */
            file_name: string;
            /** Finished At */
            finished_at: string | null;
            found: components["schemas"]["FoundOut"] | null;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Model Id */
            model_id: string | null;
            /** Parts Not In File */
            parts_not_in_file: string[];
            /** Project Id */
            project_id: string | null;
            question: components["schemas"]["filamentry__imports__schemas__QuestionOut"] | null;
            /** Reason */
            reason: string | null;
            /** Reason Code */
            reason_code: string | null;
            /** Revision Id */
            revision_id: string | null;
            /** Role */
            role: string;
            /** Size Bytes */
            size_bytes: number;
            /** Source */
            source: string;
            status: components["schemas"]["ImportStatus"];
            /** Version */
            version: number;
        };
        /**
         * ImportProgress
         * @description Files of the watched folder that are being added now.
         */
        ImportProgress: {
            /** Done */
            done: number;
            /** Total */
            total: number;
        };
        /**
         * ImportRowOut
         * @description A row of "All imports". ``kind``: a turned-down file has no page of its own.
         */
        ImportRowOut: {
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            device: components["schemas"]["Device"] | null;
            /** File Name */
            file_name: string;
            /** Finished At */
            finished_at: string | null;
            /** Folder Id */
            folder_id: string | null;
            found: components["schemas"]["FoundOut"] | null;
            /** Goes With */
            goes_with: components["schemas"]["FileOnItsWayOut"][];
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Is Demo */
            is_demo: boolean;
            /** Limit */
            limit: number | null;
            /** Measured */
            measured: number | null;
            /** Model Id */
            model_id: string | null;
            question: components["schemas"]["QuestionCode"] | null;
            /** Reason Code */
            reason_code: string | null;
            /** Size Bytes */
            size_bytes: number | null;
            status: components["schemas"]["ShownStatus"];
            /** Version */
            version: number;
        };
        /**
         * ImportSort
         * @enum {string}
         */
        ImportSort: "newest" | "oldest" | "name";
        /**
         * ImportStatus
         * @enum {string}
         */
        ImportStatus: "queued" | "parsing" | "ready" | "done" | "failed" | "duplicate" | "cancelled" | "discarded";
        /**
         * ImportTargetKind
         * @enum {string}
         */
        ImportTargetKind: "new_model" | "model" | "revision";
        /**
         * InboxAction
         * @description The one button of a row. ``None``: only its details.
         * @enum {string}
         */
        InboxAction: "review" | "note_result" | "say_how_it_went" | "enter_filament" | "confirm_print" | "show_print" | "open_printer" | "connection_details" | "open_plan" | "see_fixes" | "weigh_spool" | "see_new_plan";
        /** InboxDetail */
        InboxDetail: {
            action: components["schemas"]["InboxAction"] | null;
            action_subject: components["schemas"]["InboxSubject"] | null;
            /** Attempt Id */
            attempt_id: string | null;
            category: components["schemas"]["AlertCategory"];
            earlier_alert: components["schemas"]["RelatedAlert"] | null;
            /** Facts */
            facts: {
                [key: string]: unknown;
            };
            /** Found By */
            found_by: string | null;
            group: components["schemas"]["InboxGroup"];
            /** Has Coverage */
            has_coverage: boolean;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Is Demo */
            is_demo: boolean;
            /** Is New */
            is_new: boolean;
            /** Is To Look At */
            is_to_look_at: boolean;
            /** Is Today */
            is_today: boolean;
            kind: components["schemas"]["AlertKind"];
            /** Not Watched From */
            not_watched_from: string | null;
            outcome: components["schemas"]["InboxOutcome"] | null;
            /** Periods */
            periods: number;
            picture: components["schemas"]["InboxPicture"] | null;
            /** Pictures */
            pictures: components["schemas"]["InboxPicture"][];
            /** Pictures In Trial */
            pictures_in_trial: number;
            /** Pictures Kept Until */
            pictures_kept_until: string | null;
            print_of_alert: components["schemas"]["PrintOfAlert"] | null;
            printer: components["schemas"]["PrinterKnows"] | null;
            problem: components["schemas"]["CameraProblem"] | null;
            /** Result Noted */
            result_noted: string | null;
            /** Seen In */
            seen_in: number;
            /** Shown Periods */
            shown_periods: components["schemas"]["InboxPeriod"][];
            /**
             * Started At
             * Format: date-time
             */
            started_at: string;
            status: components["schemas"]["InboxStatus"];
            /** Subjects */
            subjects: components["schemas"]["InboxSubject"][];
            /** Text */
            text: string;
            /** Title */
            title: string;
        };
        /** InboxGap */
        InboxGap: {
            /**
             * Began At
             * Format: date-time
             */
            began_at: string;
            /**
             * Ended At
             * Format: date-time
             */
            ended_at: string;
        };
        /**
         * InboxGroup
         * @description Where a row stands in the normal view.
         * @enum {string}
         */
        InboxGroup: "large" | "also" | "closed";
        /** InboxKindCount */
        InboxKindCount: {
            /** Count */
            count: number;
            /** Is Muted */
            is_muted: boolean;
            kind: components["schemas"]["AlertKind"];
        };
        /**
         * InboxOutcome
         * @description How the problem itself stands, in the words of D7 "Inbox order". It says what the statuses
         *     ``open`` and ``closed_by_itself`` mean for this kind.
         * @enum {string}
         */
        InboxOutcome: "result_not_noted" | "needs_you" | "still_low" | "unknown_now" | "still_lost" | "lost_again" | "outside_your_hours" | "no_action_needed" | "does_not_fit" | "your_reminder" | "cancelled" | "camera_back" | "status_back" | "normal_again" | "went_on" | "fits_again" | "print_ended" | "weighed" | "confirmed" | "planned" | "kept_out" | "no_longer_fits";
        /**
         * InboxPage
         * @description Sorted by the server. Counts are for the other filters that are on.
         */
        InboxPage: {
            /** All Count */
            all_count: number;
            /**
             * As Of
             * Format: date-time
             */
            as_of: string;
            /** Failures While Muted */
            failures_while_muted: number;
            /** Has Any */
            has_any: boolean;
            /** Has Groups */
            has_groups: boolean;
            /** Items */
            items: components["schemas"]["InboxRow"][];
            /** Kind Counts */
            kind_counts: components["schemas"]["InboxKindCount"][];
            /** Limit */
            limit: number;
            /** New Count */
            new_count: number;
            /** Offset */
            offset: number;
            /** Period Total */
            period_total: number;
            /** To Look At Count */
            to_look_at_count: number;
            /** Total */
            total: number;
        };
        /** InboxPeriod */
        InboxPeriod: {
            /** Ended At */
            ended_at: string | null;
            /**
             * Started At
             * Format: date-time
             */
            started_at: string;
            /** Unwatched */
            unwatched: components["schemas"]["InboxGap"][];
        };
        /** InboxPicture */
        InboxPicture: {
            /** Gone At */
            gone_at: string | null;
            gone_why: components["schemas"]["PictureGone"] | null;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Is After Alert */
            is_after_alert: boolean;
            origin: components["schemas"]["AlertPictureOrigin"];
            /** Score */
            score: number | null;
            /**
             * Taken At
             * Format: date-time
             */
            taken_at: string;
        };
        /** InboxRow */
        InboxRow: {
            action: components["schemas"]["InboxAction"] | null;
            action_subject: components["schemas"]["InboxSubject"] | null;
            /** Attempt Id */
            attempt_id: string | null;
            category: components["schemas"]["AlertCategory"];
            group: components["schemas"]["InboxGroup"];
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Is Demo */
            is_demo: boolean;
            /** Is New */
            is_new: boolean;
            /** Is To Look At */
            is_to_look_at: boolean;
            /** Is Today */
            is_today: boolean;
            kind: components["schemas"]["AlertKind"];
            outcome: components["schemas"]["InboxOutcome"] | null;
            /** Periods */
            periods: number;
            picture: components["schemas"]["InboxPicture"] | null;
            problem: components["schemas"]["CameraProblem"] | null;
            /**
             * Started At
             * Format: date-time
             */
            started_at: string;
            status: components["schemas"]["InboxStatus"];
            /** Subjects */
            subjects: components["schemas"]["InboxSubject"][];
            /** Text */
            text: string;
            /** Title */
            title: string;
        };
        /**
         * InboxStatus
         * @description The words behind a row (D7, "Inbox order").
         * @enum {string}
         */
        InboxStatus: "open" | "back" | "closed_by_itself" | "paused_watching" | "no_longer_watched" | "to_look_at" | "not_reviewed" | "saw_it_too" | "looks_fine" | "result_noted" | "to_confirm" | "muted";
        /**
         * InboxSubject
         * @description What an alert is about, with its present name.
         */
        InboxSubject: {
            /** Code */
            code: string | null;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Kind */
            kind: string;
            /** Name */
            name: string;
        };
        /**
         * InboxWhen
         * @enum {string}
         */
        InboxWhen: "today" | "7d" | "30d" | "all";
        /** ItemAdded */
        ItemAdded: {
            /**
             * Project Id
             * Format: uuid
             */
            project_id: string;
            /** Run Ids */
            run_ids: string[];
        };
        /** ItemRemoval */
        ItemRemoval: {
            /** Version */
            version: number;
        };
        /** ItemRequest */
        ItemRequest: {
            /**
             * Model Id
             * Format: uuid
             */
            model_id: string;
            /** Plate Ids */
            plate_ids: string[];
            /** Revision Id */
            revision_id?: string | null;
            /**
             * Sets
             * @default 1
             */
            sets: number;
            /**
             * Spools
             * @default []
             */
            spools: components["schemas"]["ChosenSpoolBody"][];
        };
        /**
         * KeptFile
         * @description ``used_by`` are other models; empty when something else in the app still uses the file.
         */
        KeptFile: {
            /** Name */
            name: string;
            /** Used By */
            used_by: string[];
        };
        /** KeptPictures */
        KeptPictures: {
            /** Count */
            count: number;
            /** Size Bytes */
            size_bytes: number | null;
        };
        /**
         * KeptValue
         * @description One field of the question "This changed on another device", as the page showed it.
         *
         *     ``was_typed_here``: the value that wasn't used was the owner's own, typed on this device.
         */
        KeptValue: {
            /** Field */
            field: string;
            /** Kept */
            kept: string;
            /** Not Used */
            not_used: string;
            /**
             * Was Typed Here
             * @default false
             */
            was_typed_here: boolean;
        };
        /** KindChoiceRequest */
        KindChoiceRequest: {
            /** Attempt Id */
            attempt_id?: string | null;
            /** Muted */
            muted: boolean;
            /** Until */
            until?: string | null;
            /** Version */
            version: number;
        };
        /** KindChoiceView */
        KindChoiceView: {
            kind: components["schemas"]["AlertKind"];
            /** Muted */
            muted: boolean;
            /** Muted Until */
            muted_until: string | null;
            /** Until Attempt Id */
            until_attempt_id: string | null;
            /** Version */
            version: number;
        };
        /** KindCount */
        KindCount: {
            /** Count */
            count: number;
            kind: components["schemas"]["AlertKind"];
        };
        /** KindFound */
        KindFound: {
            /** Failures */
            failures: number;
            /** Found */
            found: number;
            kind: components["schemas"]["DetectionKind"];
        };
        /** KnownItemOut */
        KnownItemOut: {
            /** Code */
            code: string | null;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Is Demo */
            is_demo: boolean | null;
            /** Is Gone */
            is_gone: boolean;
            /** Kind */
            kind: string;
            /** Name */
            name: string;
        };
        /** LabelsPrinted */
        LabelsPrinted: {
            /** Spool Ids */
            spool_ids: string[];
        };
        /** LabelsRequest */
        LabelsRequest: {
            label: components["schemas"]["TrialLabel"] | null;
            /** Picture Ids */
            picture_ids: string[];
            /**
             * Skipped
             * @default false
             */
            skipped: boolean;
        };
        /**
         * LastKnown
         * @description What was true when the printer last said something.
         */
        LastKnown: {
            /** Age S */
            age_s: number;
            /** Job Label */
            job_label: string | null;
            /**
             * Observed At
             * Format: date-time
             */
            observed_at: string;
            status: components["schemas"]["PrinterStatus"];
        };
        /**
         * LastPrintOut
         * @description What the last confirmed print took from this spool. ``cost`` null: the spool has no price.
         */
        LastPrintOut: {
            /**
             * Attempt Id
             * Format: uuid
             */
            attempt_id: string;
            /** Cost */
            cost: string | null;
            /**
             * Grams
             * Format: decimal
             * @example 12.5
             */
            grams: string;
            /** Is Minimum */
            is_minimum: boolean;
            /** Label */
            label: string | null;
        };
        /**
         * LastReadings
         * @description What the printer said last, to stand apart with its time. Never what is so now.
         */
        LastReadings: {
            /** Active Channel */
            active_channel: number | null;
            /** Bed C */
            bed_c: number | null;
            /** Finish At */
            finish_at: string | null;
            /** Nozzle C */
            nozzle_c: number | null;
            /** Progress Pct */
            progress_pct: number | null;
            /**
             * Received At
             * Format: date-time
             */
            received_at: string;
        };
        /**
         * LastWeighing
         * @description The last amount that counts. For a spool that never had one, a weighing that waits.
         *
         *     ``gross_g`` null: the owner typed the amount. ``is_whole_story``: nothing changed the amount
         *     since, so "392 less 200 empty" is the number that is shown.
         */
        LastWeighing: {
            /** During Print */
            during_print: boolean;
            /** Empty Weight Missing */
            empty_weight_missing: boolean;
            /** Gross G */
            gross_g: string | null;
            /** Is Whole Story */
            is_whole_story: boolean;
            /**
             * Measured At
             * Format: date-time
             */
            measured_at: string;
            /** Tare G */
            tare_g: string | null;
            /** Tare Is Guess */
            tare_is_guess: boolean;
        };
        /**
         * LatestRuns
         * @description In the order of D8, "Latest runs".
         */
        LatestRuns: {
            /** Recent */
            recent: components["schemas"]["RunRow"][];
            /** Running */
            running: components["schemas"]["RunRow"][];
            /** Stopped By Ai Off */
            stopped_by_ai_off: components["schemas"]["RunRow"][];
            /** Waiting */
            waiting: components["schemas"]["RunRow"][];
            /** Waiting Total */
            waiting_total: number;
        };
        /** LateSwapMove */
        LateSwapMove: {
            /**
             * Attempt Id
             * Format: uuid
             */
            attempt_id: string;
            /**
             * From Spool Id
             * Format: uuid
             */
            from_spool_id: string;
            /** Settlement Number */
            settlement_number: number;
        };
        /**
         * LateSwapRequest
         * @description "Move it to Black C": the grams of these confirmed prints, in one step.
         */
        LateSwapRequest: {
            /** Moves */
            moves: components["schemas"]["LateSwapMove"][];
            /**
             * To Spool Id
             * Format: uuid
             */
            to_spool_id: string;
        };
        /**
         * LateSwapResult
         * @description ``event_ids``: one entry per print, to undo together; empty when that isn't possible.
         *
         *     ``left_out``: prints that were corrected or moved in the meantime, so this no longer applies to
         *     them.
         */
        LateSwapResult: {
            /** Event Ids */
            event_ids: string[];
            /** Left Out */
            left_out: string[];
            /** Moved */
            moved: string[];
            /** Spools */
            spools: components["schemas"]["SpoolAfter"][];
        };
        /**
         * LedgerStepView
         * @description ``kind`` null: a reading. ``counts``: part of the current balance.
         */
        LedgerStepView: {
            /** Attempt Id */
            attempt_id: string | null;
            /** Balance G */
            balance_g: string | null;
            /** Counts */
            counts: boolean;
            /** Grams */
            grams: string | null;
            /** Gross G */
            gross_g: string | null;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            kind: components["schemas"]["EntryKind"] | null;
            /**
             * Occurred At
             * Format: date-time
             */
            occurred_at: string;
            provenance: components["schemas"]["Provenance"];
            /** Reason */
            reason: string | null;
            /**
             * Recorded At
             * Format: date-time
             */
            recorded_at: string;
            /** Reverses Id */
            reverses_id: string | null;
            /** Settlement Number */
            settlement_number: number | null;
            /** Tare G */
            tare_g: string | null;
        };
        /** LeftOutOut */
        LeftOutOut: {
            /** File Name */
            file_name: string;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Is Gone */
            is_gone: boolean;
            /**
             * Left Out At
             * Format: date-time
             */
            left_out_at: string;
            /** Path */
            path: string;
            reason: components["schemas"]["LeftOutReason"];
        };
        /**
         * LeftOutReason
         * @enum {string}
         */
        LeftOutReason: "left_out" | "unticked" | "discarded" | "cancelled" | "forgotten" | "ignored" | "waited_90_days" | "turned_down" | "too_big";
        /** LibraryChangeOut */
        LibraryChangeOut: {
            collection: components["schemas"]["AnswerLink"] | null;
            /** Decided At */
            decided_at: string | null;
            /**
             * Ends At
             * Format: date-time
             */
            ends_at: string;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Items */
            items: components["schemas"]["ChangeItem"][];
            /**
             * Made At
             * Format: date-time
             */
            made_at: string;
            /** Name */
            name: string | null;
            /**
             * Run Id
             * Format: uuid
             */
            run_id: string;
            same_name: components["schemas"]["AnswerLink"] | null;
            /** Sample */
            sample: boolean;
            sort: components["schemas"]["ChangeSort"];
            state: components["schemas"]["ChangeState"];
        };
        /**
         * LibraryCounts
         * @description The numbers of the contents list. Only ``archived`` counts archived models.
         */
        LibraryCounts: {
            /** All Models */
            all_models: number;
            /** Archived */
            archived: number;
            /** Favourites */
            favourites: number;
            /** Recently Opened */
            recently_opened: number;
            /** Tags */
            tags: number;
        };
        /**
         * LibraryFilter
         * @description The library's filters as the owner sees and edits them.
         */
        LibraryFilter: {
            /** Collection */
            collection?: string | null;
            /** Colour Name */
            colour_name?: string | null;
            /**
             * Favourites Only
             * @default false
             */
            favourites_only: boolean;
            fit?: components["schemas"]["FitResult"] | null;
            /**
             * Include Archived
             * @default false
             */
            include_archived: boolean;
            last_outcome?: components["schemas"]["PrintOutcome"] | null;
            /** Material */
            material?: string | null;
            /** Printer Name */
            printer_name?: string | null;
            /**
             * Tags
             * @default []
             */
            tags: string[];
            /** Text */
            text?: string | null;
        };
        /**
         * LibrarySort
         * @description Each order has its own direction. Unknown stays last, also when it is turned round.
         * @enum {string}
         */
        LibrarySort: "relevance" | "recent" | "last_printed" | "added" | "updated" | "name";
        /**
         * LicenceGroup
         * @enum {string}
         */
        LicenceGroup: "own_work" | "credit_maker" | "not_for_sale" | "unknown";
        /** LinkedItemOut */
        LinkedItemOut: {
            /** Code */
            code: string | null;
            /** Corrected By Event Id */
            corrected_by_event_id: string | null;
            /** Detail */
            detail: (components["schemas"]["TextPart"] | components["schemas"]["LinkPart"] | components["schemas"]["NamePart"] | components["schemas"]["SuggestedTagPart"] | components["schemas"]["AcceptedTagPart"])[];
            /** Facts */
            facts: {
                [key: string]: unknown;
            };
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Is Gone */
            is_gone: boolean;
            /** Kind */
            kind: string;
            /** Name */
            name: string | null;
            /** Sentence */
            sentence: (components["schemas"]["TextPart"] | components["schemas"]["LinkPart"] | components["schemas"]["NamePart"] | components["schemas"]["SuggestedTagPart"] | components["schemas"]["AcceptedTagPart"])[];
        };
        /** LinkHealthOut */
        LinkHealthOut: {
            /** Paused Until */
            paused_until: string | null;
            /** Since */
            since: string | null;
            state: components["schemas"]["LinkState-Output"];
        };
        /** LinkMatch */
        LinkMatch: {
            /**
             * Model Id
             * Format: uuid
             */
            model_id: string;
            /** Model Name */
            model_name: string;
            /** Url */
            url: string;
        };
        /** LinkMatches */
        LinkMatches: {
            /** Matches */
            matches: components["schemas"]["LinkMatch"][];
        };
        /**
         * LinkPart
         * @description A link to an item, with the name (and for a spool the code) of that moment.
         */
        LinkPart: {
            /** Code */
            code: string | null;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Kind */
            kind: string;
            /** Name */
            name: string;
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            type: "link";
        };
        /** LinkState */
        "LinkState-Input": {
            /** Is Working */
            is_working: boolean;
        };
        /**
         * LinkState
         * @description The printer connection and the AI.
         * @enum {string}
         */
        "LinkState-Output": "working" | "unknown" | "lost" | "no_free_connection" | "paused" | "off" | "no_answer";
        /**
         * ListChoices
         * @description Counts follow the search and the other choices, never the choice itself.
         */
        ListChoices: {
            /** Colours */
            colours: components["schemas"]["filamentry__filament__schemas_list__Choice"][];
            /** Everything */
            everything: number;
            /** Loaded */
            loaded: number;
            /** Materials */
            materials: components["schemas"]["filamentry__filament__schemas_list__Choice"][];
            /** Needs Weighing */
            needs_weighing: number;
        };
        /** ListedPlateView */
        ListedPlateView: {
            /** Name */
            name: string | null;
            /** Number */
            number: string | null;
            /**
             * Plate Id
             * Format: uuid
             */
            plate_id: string;
            /** Prints */
            prints: components["schemas"]["ListedPrintView"][];
        };
        /** ListedPrintView */
        ListedPrintView: {
            /** Copy Number */
            copy_number: number;
            /** Is Demo */
            is_demo: boolean;
            /** Is Waiting */
            is_waiting: boolean;
            /**
             * Run Id
             * Format: uuid
             */
            run_id: string;
            /** Spools */
            spools: components["schemas"]["PlannedSpoolView"][];
        };
        /**
         * ListTotal
         * @description Only when the filters leave one material and one colour. Whole grams, each rounded down.
         *
         *     ``free_g`` and ``most_on_one_g`` null: of no spool is a free amount known, because each is
         *     unknown or can't be used now. ``is_about``: a rough, estimated or at most amount is in it.
         */
        ListTotal: {
            /** Colour Name */
            colour_name: string;
            /** Free G */
            free_g: string | null;
            /** Is About */
            is_about: boolean;
            /** Material */
            material: string;
            /** Most On One G */
            most_on_one_g: string | null;
            /** Not Counted */
            not_counted: components["schemas"]["NotCounted"][];
        };
        /**
         * LoadedSpools
         * @description The line under "Only spools in the printer".
         */
        LoadedSpools: {
            /** Can Be Chosen */
            can_be_chosen: boolean;
            /** Has Printer */
            has_printer: boolean;
            holder: components["schemas"]["filamentry__catalogue__schemas__SlotOut"];
            /** Slots */
            slots: components["schemas"]["filamentry__catalogue__schemas__SlotOut"][];
            /** Slots Known */
            slots_known: boolean;
            source: components["schemas"]["filamentry__printer__contracts__SourceKind"];
        };
        /**
         * LogAttemptRequest
         * @description What was printed: a name, a plate, or ``copies`` of a revision.
         */
        LogAttemptRequest: {
            /**
             * Contents
             * @default []
             */
            contents: components["schemas"]["ContentResultRequest"][];
            /**
             * Copies
             * @default 1
             */
            copies: number;
            /** Ended At */
            ended_at?: string | null;
            /** History Grams */
            history_grams?: string | null;
            /**
             * Imported
             * @default false
             */
            imported: boolean;
            /** Lines */
            lines?: components["schemas"]["UsageLineRequest"][] | null;
            /** Name */
            name?: string | null;
            /** Notes */
            notes?: string | null;
            photo?: components["schemas"]["PhotoChoice"] | null;
            /** Planned Run Id */
            planned_run_id?: string | null;
            /** Plate Id */
            plate_id?: string | null;
            /** Printer Id */
            printer_id?: string | null;
            result?: components["schemas"]["OwnerResult"] | null;
            /** Revision Id */
            revision_id?: string | null;
            /** Started At */
            started_at?: string | null;
            /** Status */
            status?: ("started" | "finished" | "failed") | null;
        };
        /** LoosePhotoView */
        LoosePhotoView: {
            /**
             * Id
             * Format: uuid
             */
            id: string;
        };
        /**
         * LostFilter
         * @description A tag or collection that a saved search used and that was deleted since.
         */
        LostFilter: {
            /** Filter */
            filter: string;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Name */
            name: string;
        };
        /** ManualEstimateIn */
        ManualEstimateIn: {
            /**
             * Channels
             * @default []
             */
            channels: components["schemas"]["ChannelIn"][];
            /** Duration S */
            duration_s?: number | null;
            /** For Filaments */
            for_filaments?: components["schemas"]["FilamentChoiceModel"][] | null;
            /** Grams Include Waste */
            grams_include_waste?: boolean | null;
            /**
             * Not Used
             * @default []
             */
            not_used: number[];
            /** Total Grams */
            total_grams?: string | null;
        };
        /** MarksRequest */
        MarksRequest: {
            /** Items */
            items: components["schemas"]["ShownAlert"][];
            /** Seen */
            seen: boolean;
        };
        /** MarksResult */
        MarksResult: {
            /** Changed */
            changed: number;
            /** Event Id */
            event_id: string | null;
            /** Left Alone */
            left_alone: string[];
        };
        /** MatchRequest */
        MatchRequest: {
            /**
             * Not In Library
             * @default false
             */
            not_in_library: boolean;
            /**
             * Not Used
             * @default []
             */
            not_used: components["schemas"]["KeptValue"][];
            /** Planned Run Id */
            planned_run_id?: string | null;
            /** Plate Id */
            plate_id?: string | null;
            /** Version */
            version: number;
        };
        /** MatchView */
        MatchView: {
            /** Confirmed By */
            confirmed_by: string;
            /** Evidence */
            evidence: {
                [key: string]: unknown;
            };
            /** Method */
            method: string;
            /** Plate Id */
            plate_id: string | null;
        };
        /**
         * MaterialOrigin
         * @enum {string}
         */
        MaterialOrigin: "slicer" | "print_of_revision" | "print_of_model" | "entered";
        /** MaterialOut */
        MaterialOut: {
            /** Filaments */
            filaments: components["schemas"]["Filament"][];
            origin: components["schemas"]["MaterialOrigin"];
            /**
             * Print Failed
             * @default false
             */
            print_failed: boolean;
            /** Revision Label */
            revision_label?: string | null;
        };
        /**
         * MaterialState
         * @enum {string}
         */
        MaterialState: "fits" | "does_not_fit" | "cannot_judge";
        /**
         * MaterialVerdict
         * @description Whether one copy of a model can be printed with the spools there are.
         */
        MaterialVerdict: {
            /**
             * Colour Change Waste Missing
             * @default false
             */
            colour_change_waste_missing: boolean;
            /** Distinct Plates */
            distinct_plates: number;
            least_left?: components["schemas"]["SpoolLeft"] | null;
            /**
             * Left Out Optional
             * @default []
             */
            left_out_optional: components["schemas"]["PartRef"][];
            /**
             * Model Id
             * Format: uuid
             */
            model_id: string;
            /**
             * Other Spool Has Enough
             * @default false
             */
            other_spool_has_enough: boolean;
            /** Plates Fitting */
            plates_fitting: number | null;
            /** Plates Total */
            plates_total: number;
            reason?: components["schemas"]["CannotJudge"] | null;
            shortfall?: components["schemas"]["filamentry__planner__contracts__Shortfall"] | null;
            state: components["schemas"]["MaterialState"];
        };
        /**
         * MeaningField
         * @enum {string}
         */
        MeaningField: "name" | "other_name" | "tag" | "note" | "part_name";
        /**
         * MeaningReason
         * @description The best pair of words. Without one a model isn't in the answer.
         */
        MeaningReason: {
            field: components["schemas"]["MeaningField"];
            /** Text */
            text: string;
            /** Word */
            word: string;
        };
        /** MeaningResults */
        MeaningResults: {
            /** Is First Clearly Closest */
            is_first_clearly_closest: boolean;
            /** Items */
            items: components["schemas"]["CloseModel"][];
            /** Models Ready */
            models_ready: number;
            /** Models Total */
            models_total: number;
            state: components["schemas"]["MeaningState"];
        };
        /**
         * MeaningState
         * @enum {string}
         */
        MeaningState: "ready" | "building" | "off" | "not_set_up" | "no_answer";
        /**
         * MeasuredOut
         * @description What this weighing says about the print of the form: its grams, or why it says nothing.
         */
        MeasuredOut: {
            reason: components["schemas"]["NotMeasuredReason"] | null;
            /** Used G */
            used_g: string | null;
        };
        /**
         * MeasuredSides
         * @description Millimetres. A side that wasn't measured is null.
         */
        "MeasuredSides-Input": {
            /** X */
            x?: number | string | null;
            /** Y */
            y?: number | string | null;
            /** Z */
            z?: number | string | null;
        };
        /**
         * MeasuredSides
         * @description Millimetres. A side that wasn't measured is null.
         */
        "MeasuredSides-Output": {
            /** X */
            x?: string | null;
            /** Y */
            y?: string | null;
            /** Z */
            z?: string | null;
        };
        /** MergeInto */
        MergeInto: {
            /**
             * Into Id
             * Format: uuid
             */
            into_id: string;
        };
        /** MergeRequest */
        MergeRequest: {
            /** Keep Result */
            keep_result?: string | null;
            /**
             * Other Attempt Id
             * Format: uuid
             */
            other_attempt_id: string;
            /** Other Version */
            other_version?: number | null;
            /** Version */
            version: number;
        };
        /** MissedLooks */
        MissedLooks: {
            /** Count */
            count: number;
            reason: components["schemas"]["MissReason"];
        };
        /** MissedPictures */
        MissedPictures: {
            /** Count */
            count: number;
            reason: components["schemas"]["MissReason"];
        };
        /** MissingFileOut */
        MissingFileOut: {
            /** File Name */
            file_name: string;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /**
             * Missing Since
             * Format: date-time
             */
            missing_since: string;
            /** Model Id */
            model_id: string | null;
            /** Path */
            path: string;
            /** Places */
            places: components["schemas"]["WatchedPlaceOut"][];
        };
        /**
         * MissReason
         * @description Why a look wasn't checked, in the order of D7.
         * @enum {string}
         */
        MissReason: "no_frame" | "stale_frame" | "frozen_frame" | "unsupported_picture" | "model_unavailable" | "model_timeout" | "invalid_reply" | "not_run" | "skipped" | "not_on_yet" | "detection_off" | "ai_off" | "no_picture_model" | "watching_paused" | "before_first_status" | "sample_ai_only";
        /**
         * MistakeSort
         * @enum {string}
         */
        MistakeSort: "missed" | "false_alarm";
        /**
         * ModelCandidate
         * @description A plate that this print may be of, always with the same four facts.
         */
        ModelCandidate: {
            /** Already Printed */
            already_printed: boolean;
            colours: components["schemas"]["CandidateFact"];
            file: components["schemas"]["CandidateFact"];
            /**
             * Model Id
             * Format: uuid
             */
            model_id: string;
            /** Model Name */
            model_name: string;
            name: components["schemas"]["CandidateFact"];
            /** Plate Count */
            plate_count: number;
            /**
             * Plate Id
             * Format: uuid
             */
            plate_id: string;
            /** Plate Name */
            plate_name: string;
            time: components["schemas"]["CandidateFact"];
        };
        /** ModelCandidates */
        ModelCandidates: {
            /** Items */
            items: components["schemas"]["ModelCandidate"][];
            /** Models With Same Colours */
            models_with_same_colours: number;
        };
        /** ModelChoice */
        ModelChoice: {
            /**
             * Model Id
             * Format: uuid
             */
            model_id: string;
            /** Name */
            name: string;
        };
        /** ModelComparison */
        ModelComparison: {
            first: components["schemas"]["filamentry__catalogue__schemas_model__ComparedSide"];
            /** Is Same Model */
            is_same_model: boolean;
            /** Rows */
            rows: components["schemas"]["RowDifference"][];
            second: components["schemas"]["filamentry__catalogue__schemas_model__ComparedSide"];
        };
        /** ModelCreate */
        ModelCreate: {
            /**
             * Aliases
             * @default []
             */
            aliases: string[];
            /** Attribution */
            attribution?: string | null;
            /**
             * Collections
             * @default []
             */
            collections: string[];
            /** Creator */
            creator?: string | null;
            /** Description */
            description?: string | null;
            /** Licence */
            licence?: string | null;
            /** Name */
            name: string;
            /** Notes */
            notes?: string | null;
            /** Origin */
            origin?: string | null;
            /** Source Url */
            source_url?: string | null;
            /**
             * Tags
             * @default []
             */
            tags: string[];
        };
        /** ModelCreated */
        ModelCreated: {
            /**
             * Model Id
             * Format: uuid
             */
            model_id: string;
            /**
             * Part Id
             * Format: uuid
             */
            part_id: string;
            /**
             * Same Link
             * @default []
             */
            same_link: components["schemas"]["LinkMatch"][];
        };
        /** ModelDeleted */
        ModelDeleted: {
            /**
             * Id
             * Format: uuid
             */
            id: string;
        };
        /** ModelDetail */
        ModelDetail: {
            /**
             * Added At
             * Format: date-time
             */
            added_at: string;
            /** Aliases */
            aliases: string[];
            /** Archived */
            archived: boolean;
            /** Archived Parts */
            archived_parts: components["schemas"]["ArchivedPart"][];
            /** Attribution */
            attribution: string | null;
            /** Collections */
            collections: string[];
            /** Creator */
            creator: string | null;
            /** Description */
            description: string | null;
            /** Favourite */
            favourite: boolean;
            /** Files */
            files: components["schemas"]["FileOut"][];
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Is Demo */
            is_demo: boolean;
            /** Is Simple */
            is_simple: boolean;
            /** Licence */
            licence: string | null;
            /** Name */
            name: string;
            /** Notes */
            notes: string | null;
            /** Origin */
            origin: string | null;
            /** Parts */
            parts: components["schemas"]["PartOut"][];
            /** Prints With Unknown Contents */
            prints_with_unknown_contents: components["schemas"]["PrintOut"][];
            /** Proven */
            proven: boolean;
            /** Same File As */
            same_file_as: components["schemas"]["SameFile"][];
            /** Sources */
            sources: components["schemas"]["SourceOut"][];
            /** Suggested Part Name */
            suggested_part_name: string | null;
            /** Tags */
            tags: components["schemas"]["TagOut"][];
            /** Version */
            version: number;
        };
        /** ModelDraftOut */
        ModelDraftOut: {
            /** Can Save */
            can_save: boolean;
            draft: components["schemas"]["ImportDraft"];
            /** Files */
            files: components["schemas"]["DraftFileOut"][];
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /**
             * Model Id
             * Format: uuid
             */
            model_id: string;
            /** Outcome Key */
            outcome_key: string;
            /** Outcomes */
            outcomes: components["schemas"]["PlateOutcomeOut"][];
            /** Questions */
            questions: components["schemas"]["filamentry__imports__schemas_adding__QuestionOut"][];
            /** Revisions */
            revisions: components["schemas"]["RevisionOutcomeOut"][];
            /** Ticks Cleared */
            ticks_cleared: boolean;
            /** Version */
            version: number;
            /** Waiting For */
            waiting_for: components["schemas"]["WaitingFor"][];
        };
        /** ModelFacts */
        ModelFacts: {
            filament: components["schemas"]["FactGroup_FilamentFacts_"];
            files: components["schemas"]["FactGroup_FileFacts_"];
            /**
             * Model Id
             * Format: uuid
             */
            model_id: string;
            plan: components["schemas"]["FactGroup_PlanFacts_"];
            prints: components["schemas"]["FactGroup_PrintFacts_"];
        };
        /** ModelFiles */
        ModelFiles: {
            /** Files */
            files: components["schemas"]["FileRow"][];
            /** Is Being Added */
            is_being_added: boolean;
        };
        /** ModelHead */
        ModelHead: {
            /**
             * Added At
             * Format: date-time
             */
            added_at: string;
            /** Attribution */
            attribution: string | null;
            /** Basis */
            basis: string;
            /** Collections */
            collections: components["schemas"]["NamedItem"][];
            /** Creator */
            creator: string | null;
            /** Description */
            description: string | null;
            description_origin: components["schemas"]["DescriptionOrigin"] | null;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Is Archived */
            is_archived: boolean;
            /** Is Demo */
            is_demo: boolean;
            /** Is Favourite */
            is_favourite: boolean;
            /** Is Simple */
            is_simple: boolean;
            /** Licence */
            licence: string | null;
            /** Links */
            links: components["schemas"]["SourceOut"][];
            /** Name */
            name: string;
            /** Notes */
            notes: string | null;
            /** Only Part Id */
            only_part_id: string | null;
            /** Origin */
            origin: string | null;
            /** Other Names */
            other_names: string[];
            /** Own Tags Only */
            own_tags_only: boolean;
            /** Related */
            related: components["schemas"]["RelatedModel"][];
            /** Same File */
            same_file: components["schemas"]["SameFile"][];
            /** Tags */
            tags: components["schemas"]["TagOut"][];
            /** Version */
            version: number;
        };
        /** ModelHit */
        ModelHit: {
            /** Best Revisions */
            best_revisions: components["schemas"]["RevisionEvidence"][];
            /** Matched */
            matched: {
                [key: string]: string;
            };
            /**
             * Model Id
             * Format: uuid
             */
            model_id: string;
            /** Name */
            name: string;
        };
        /** ModelList */
        ModelList: {
            /** Items */
            items: components["schemas"]["ModelSummary"][];
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
            search: components["schemas"]["SearchOutcome"] | null;
            /** Total */
            total: number;
        };
        /** ModelOpened */
        ModelOpened: {
            /** Search Text */
            search_text?: string | null;
        };
        /** ModelPage */
        ModelPage: {
            button: components["schemas"]["PrintButton"] | null;
            /** Can */
            can: {
                [key: string]: components["schemas"]["filamentry__catalogue__schemas_model__ReasonCode"] | null;
            };
            /** Figures */
            figures?: null;
            /** Has Good Print */
            has_good_print: boolean;
            /** In Use */
            in_use: string | null;
            material: components["schemas"]["MaterialOut"] | null;
            model: components["schemas"]["ModelHead"];
            /** Next Revision Label */
            next_revision_label: string | null;
            /** Owner Chose */
            owner_chose: boolean;
            parts: components["schemas"]["PartsBlock"] | null;
            /** Plates */
            plates?: null;
            /** Rev Missing */
            rev_missing: boolean;
            /** Revisions */
            revisions: components["schemas"]["PageRevision"][];
            /** Shown */
            shown: string | null;
            size: components["schemas"]["SizeOut"] | null;
        };
        /** ModelPlatesOut */
        ModelPlatesOut: {
            /** Plates */
            plates: components["schemas"]["PlateOut"][];
            totals: components["schemas"]["TotalsOut"];
        };
        /**
         * ModelRow
         * @description What a row needs to show and open a model, and to choose its button.
         */
        ModelRow: {
            /** Favourite */
            favourite: boolean;
            /** Good Prints */
            good_prints: number;
            /** Has File */
            has_file: boolean;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Is Demo */
            is_demo: boolean;
            /** Name */
            name: string;
            /** Needed Parts */
            needed_parts: number;
            /** Preview File Id */
            preview_file_id: string | null;
            preview_state: components["schemas"]["PreviewState"];
        };
        /** ModelSizeForm */
        ModelSizeForm: {
            measured_mm: components["schemas"]["MeasuredSides-Input"] | null;
            /** Version */
            version: number;
        };
        /**
         * ModelStanding
         * @description Facts for the status line of a tile (D1, "Tile"). The page makes the words.
         *
         *     Only needed parts count, each with its own revision in use. Prints that wait for an answer
         *     aren't here, because the library only learns about confirmed ones.
         */
        ModelStanding: {
            /** Demo Prints */
            demo_prints: number;
            /** Failed Unknown Contents */
            failed_unknown_contents: boolean;
            /** Good Prints */
            good_prints: number;
            /** Has File */
            has_file: boolean;
            /** Has Holes */
            has_holes: boolean | null;
            /** In Use */
            in_use: components["schemas"]["PartStandingOut"][];
            last_result: components["schemas"]["PrintResult"] | null;
            /** Needed Parts */
            needed_parts: number;
            /** Parts Failed */
            parts_failed: number;
            /** Parts Fitting */
            parts_fitting: number;
            /** Parts Poor Fit */
            parts_poor_fit: number;
            /** Parts Printed */
            parts_printed: number;
            /** Pieces Missing */
            pieces_missing: boolean;
            /** Plates Unknown Contents */
            plates_unknown_contents: number;
            /** Same File As */
            same_file_as: components["schemas"]["SameFile"][];
            /** Unreadable File */
            unreadable_file: boolean;
        };
        /** ModelSuggestion */
        ModelSuggestion: {
            /** Is Demo */
            is_demo: boolean;
            /**
             * Model Id
             * Format: uuid
             */
            model_id: string;
            /** Name */
            name: string;
            /** Preview File Id */
            preview_file_id: string | null;
            reason: components["schemas"]["Reason"];
        };
        /** ModelSuggestions */
        ModelSuggestions: {
            /** Is Demo */
            is_demo: boolean;
            /**
             * Model Id
             * Format: uuid
             */
            model_id: string;
            /** Model Name */
            model_name: string;
            /** Own Tags */
            own_tags: string[];
            /** Own Tags Only */
            own_tags_only: boolean;
            /** Suggestions */
            suggestions: components["schemas"]["TagSuggestionOut"][];
        };
        /** ModelSummary */
        ModelSummary: {
            /**
             * Added At
             * Format: date-time
             */
            added_at: string;
            /** Archived At */
            archived_at: string | null;
            /** Avoid */
            avoid?: components["schemas"]["AvoidRevision"][];
            /**
             * Best Revisions
             * @deprecated
             */
            best_revisions: components["schemas"]["OldRevision"][];
            /** Collections */
            collections: components["schemas"]["NamedItem"][];
            /** Creator */
            creator: string | null;
            /** Favourite */
            favourite: boolean;
            /** Filaments */
            filaments: components["schemas"]["Filament"][];
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Is Demo */
            is_demo: boolean;
            /** Is Simple */
            is_simple: boolean;
            /** Last Opened At */
            last_opened_at: string | null;
            last_print: components["schemas"]["PrintOut"] | null;
            licence_group: components["schemas"]["LicenceGroup"];
            /**
             * Matched
             * @deprecated
             */
            matched: {
                [key: string]: string;
            };
            /** Name */
            name: string;
            /** Other Names */
            other_names?: string[];
            /** Preview File Id */
            preview_file_id: string | null;
            preview_state: components["schemas"]["PreviewState"];
            /**
             * Print Count
             * @deprecated
             */
            print_count: number;
            /**
             * Prints With Unknown Contents
             * @deprecated
             */
            prints_with_unknown_contents: number;
            /** Proven */
            proven: boolean;
            /** Reasons */
            reasons: components["schemas"]["Reason"][];
            /** Revisions With File */
            revisions_with_file: number | null;
            /** Set Quantity */
            set_quantity: number | null;
            size_mm: components["schemas"]["SizeMm"] | null;
            source_kind: components["schemas"]["filamentry__library__contracts_browse__SourceKind"];
            standing: components["schemas"]["ModelStanding"];
            /** Tags */
            tags: string[];
        };
        /**
         * ModelUpdate
         * @description Replaces the editable values; ``version`` is the one that was read.
         */
        ModelUpdate: {
            /** Aliases */
            aliases: string[];
            /** Attribution */
            attribution: string | null;
            /** Collections */
            collections: string[];
            /** Creator */
            creator: string | null;
            /** Description */
            description: string | null;
            /** Licence */
            licence: string | null;
            /** Name */
            name: string;
            /** Notes */
            notes: string | null;
            /** Origin */
            origin: string | null;
            /** Version */
            version: number;
        };
        /** MonitoringRequest */
        MonitoringRequest: {
            length?: components["schemas"]["PauseLength"] | null;
            /** Paused */
            paused: boolean;
            /** Paused Until */
            paused_until?: string | null;
        };
        /** MutedKind */
        MutedKind: {
            kind: components["schemas"]["AlertKind"];
            /** Until */
            until: string | null;
            /** Until Attempt Id */
            until_attempt_id: string | null;
        };
        /** NameDecline */
        NameDecline: {
            /**
             * Model Id
             * Format: uuid
             */
            model_id: string;
            /** Text */
            text: string;
        };
        /** NamedItem */
        NamedItem: {
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Name */
            name: string;
        };
        /**
         * NameOffer
         * @description Earlier words that found nothing, to add as another name of the model that was opened.
         */
        NameOffer: {
            /**
             * Model Id
             * Format: uuid
             */
            model_id: string;
            /** Text */
            text: string;
        };
        /**
         * NamePart
         * @description A bold name without a link, such as the name a model had before.
         */
        NamePart: {
            /** Text */
            text: string;
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            type: "name";
        };
        /** NameSuggestion */
        NameSuggestion: {
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Models */
            models: number;
            /** Name */
            name: string;
            /** Ranges */
            ranges: components["schemas"]["TextRange"][];
        };
        /**
         * NearMisses
         * @description What to offer when nothing was found. Tags and archived models ignore the filters.
         */
        NearMisses: {
            /** Archived */
            archived: components["schemas"]["ArchivedMatch"][];
            /** Suggested Tags */
            suggested_tags: components["schemas"]["SuggestedTagMatch"][];
            /** Without Any Filter */
            without_any_filter: number;
            /** Without Filters */
            without_filters: components["schemas"]["WithoutFilter"][];
        };
        /**
         * NeededGrams
         * @description What the needed plates take together, without the spare.
         */
        NeededGrams: {
            /** Is Complete */
            is_complete: boolean;
            /** Known G */
            known_g: string | null;
            /** Pieces Not Counted */
            pieces_not_counted: number;
            source: components["schemas"]["GramsSource"] | null;
            /** Unknown Plates */
            unknown_plates: components["schemas"]["PlateRef"][];
            /** Waste Missing */
            waste_missing: boolean;
        };
        /**
         * NeedsNumber
         * @description Why a print needs a number from the owner. The first that applies (J15.18).
         * @enum {string}
         */
        NeedsNumber: "result_not_known" | "still_printing" | "same_print" | "merged" | "part_not_recognised" | "spool_unknown" | "spool_changed" | "weighed_in_between" | "no_estimate" | "estimate_old" | "estimate_not_confirmed" | "more_than_left" | "spool_still_open" | "not_confirmed";
        /** NewActivityOut */
        NewActivityOut: {
            /** Count */
            count: number;
            /** Groups */
            groups: components["schemas"]["ActivityGroupOut"][];
            totals: components["schemas"]["ActivityTotalsOut"];
        };
        /** NewFolderIn */
        NewFolderIn: {
            /**
             * Inner Folders
             * @default replace
             * @enum {string}
             */
            inner_folders: "replace" | "keep_both";
            /** @default 10m */
            interval: components["schemas"]["CheckInterval"];
            /** Path */
            path: string;
        };
        /** NewModelDraftIn */
        NewModelDraftIn: {
            /** For Filament */
            for_filament?: components["schemas"]["FilamentChoiceModel"][] | null;
            /**
             * Model Id
             * Format: uuid
             */
            model_id: string;
            /** Plate Id */
            plate_id?: string | null;
            purpose: components["schemas"]["DraftPurpose"];
            /** Revision Id */
            revision_id?: string | null;
        };
        /**
         * NewSpoolStart
         * @description ``expected_code`` is only final after saving: another spool can be added in between.
         */
        NewSpoolStart: {
            empty_weight: components["schemas"]["SimilarEmptyWeight"] | null;
            /** Expected Code */
            expected_code: string;
            /** Name */
            name: string | null;
        };
        /** NewTag */
        NewTag: {
            /** Tag */
            tag: string;
        };
        /** NewTrialRequest */
        NewTrialRequest: {
            kind: components["schemas"]["TrialKind"];
        };
        /** NotCounted */
        NotCounted: {
            reason: components["schemas"]["WhyNotFree"];
            spool: components["schemas"]["SpoolRefOut"];
        };
        /**
         * NotCountedReason
         * @enum {string}
         */
        NotCountedReason: "order_unknown" | "empty_weight_unknown" | "undone";
        /**
         * NotMeasuredReason
         * @enum {string}
         */
        NotMeasuredReason: "not_weighed" | "unknown" | "at_most" | "rough" | "estimated" | "other_print" | "not_lighter";
        /** ObservationView */
        ObservationView: {
            /** Bed C */
            bed_c: number | null;
            /** Nozzle C */
            nozzle_c: number | null;
            /**
             * Observed At
             * Format: date-time
             */
            observed_at: string;
            /** Progress Pct */
            progress_pct: number | null;
            /** Remaining S */
            remaining_s: number | null;
            /** Status */
            status: string | null;
        };
        /**
         * ObservedChannel
         * @description A channel report. It never proves which physical spool is loaded or what it weighs.
         */
        ObservedChannel: {
            /**
             * Active
             * @default false
             */
            active: boolean;
            /** Channel */
            channel: number;
            /** Colour Name */
            colour_name?: string | null;
            /** Condition */
            condition: string;
            /** Label */
            label?: string | null;
        };
        /**
         * ObstacleOut
         * @description Why the spool can't be marked as used up now.
         */
        ObstacleOut: {
            /** Attempt Id */
            attempt_id: string | null;
            obstacle: components["schemas"]["UsedUpObstacle"];
            /** Plates */
            plates?: string[];
            /** Print Label */
            print_label: string | null;
            /** Reserved G */
            reserved_g?: string | null;
        };
        /** OfflineFolderOut */
        OfflineFolderOut: {
            /** Name */
            name: string;
            /** Since */
            since: string | null;
        };
        /** OldCount */
        OldCount: {
            /** Count */
            count: number;
            /** Value */
            value: string;
        };
        /** OldFacets */
        OldFacets: {
            /** Materials */
            materials: components["schemas"]["OldCount"][];
        };
        /** OldRevision */
        OldRevision: {
            fit: components["schemas"]["FitResult"];
            /**
             * Part Id
             * Format: uuid
             */
            part_id: string;
            /** Part Name */
            part_name: string | null;
            /**
             * Revision Id
             * Format: uuid
             */
            revision_id: string;
            /** Revision Label */
            revision_label: string;
        };
        /**
         * OnHandCounts
         * @description How many models "Fits filament on hand" puts in each section.
         */
        OnHandCounts: {
            /** Cannot Judge */
            cannot_judge: number;
            /** Does Not Fit */
            does_not_fit: number;
            /** Fits */
            fits: number;
        };
        /** OtherName */
        OtherName: {
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /**
             * Model Id
             * Format: uuid
             */
            model_id: string;
            /** Model Name */
            model_name: string;
            /** Name */
            name: string;
            /** Version */
            version: number;
        };
        /** OtherNameCreate */
        OtherNameCreate: {
            /**
             * Model Id
             * Format: uuid
             */
            model_id: string;
            /** Name */
            name: string;
        };
        /** OtherNameRename */
        OtherNameRename: {
            /** Name */
            name: string;
            /** Version */
            version: number;
        };
        /** OtherPrintRequest */
        OtherPrintRequest: {
            /**
             * Other Attempt Id
             * Format: uuid
             */
            other_attempt_id: string;
            /** Version */
            version: number;
        };
        /**
         * OwnerResult
         * @description How the owner says a print went. ``unknown`` is "Don't know yet": nothing counts then.
         * @enum {string}
         */
        OwnerResult: "good" | "partly_good" | "failed" | "cancelled" | "unknown";
        /** OwnTagsForm */
        OwnTagsForm: {
            /** Own Tags Only */
            own_tags_only: boolean;
        };
        /** Page[ActivityEventOut] */
        Page_ActivityEventOut_: {
            /** Items */
            items: components["schemas"]["ActivityEventOut"][];
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
            /** Total */
            total: number;
        };
        /** Page[ActivityGroupOut] */
        Page_ActivityGroupOut_: {
            /** Items */
            items: components["schemas"]["ActivityGroupOut"][];
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
            /** Total */
            total: number;
        };
        /** Page[AttemptView] */
        Page_AttemptView_: {
            /** Items */
            items: components["schemas"]["AttemptView"][];
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
            /** Total */
            total: number;
        };
        /** Page[DatesView] */
        Page_DatesView_: {
            /** Items */
            items: components["schemas"]["DatesView"][];
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
            /** Total */
            total: number;
        };
        /** Page[EstimateOut] */
        Page_EstimateOut_: {
            /** Items */
            items: components["schemas"]["EstimateOut"][];
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
            /** Total */
            total: number;
        };
        /** Page[FirstLookGroupOut] */
        Page_FirstLookGroupOut_: {
            /** Items */
            items: components["schemas"]["FirstLookGroupOut"][];
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
            /** Total */
            total: number;
        };
        /** Page[FolderFileOut] */
        Page_FolderFileOut_: {
            /** Items */
            items: components["schemas"]["FolderFileOut"][];
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
            /** Total */
            total: number;
        };
        /** Page[HistoryLineOut] */
        Page_HistoryLineOut_: {
            /** Items */
            items: components["schemas"]["HistoryLineOut"][];
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
            /** Total */
            total: number;
        };
        /** Page[ImportOut] */
        Page_ImportOut_: {
            /** Items */
            items: components["schemas"]["ImportOut"][];
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
            /** Total */
            total: number;
        };
        /** Page[KindChoiceView] */
        Page_KindChoiceView_: {
            /** Items */
            items: components["schemas"]["KindChoiceView"][];
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
            /** Total */
            total: number;
        };
        /** Page[LedgerStepView] */
        Page_LedgerStepView_: {
            /** Items */
            items: components["schemas"]["LedgerStepView"][];
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
            /** Total */
            total: number;
        };
        /** Page[LeftOutOut] */
        Page_LeftOutOut_: {
            /** Items */
            items: components["schemas"]["LeftOutOut"][];
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
            /** Total */
            total: number;
        };
        /** Page[MissingFileOut] */
        Page_MissingFileOut_: {
            /** Items */
            items: components["schemas"]["MissingFileOut"][];
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
            /** Total */
            total: number;
        };
        /** Page[ObservationView] */
        Page_ObservationView_: {
            /** Items */
            items: components["schemas"]["ObservationView"][];
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
            /** Total */
            total: number;
        };
        /** Page[OtherName] */
        Page_OtherName_: {
            /** Items */
            items: components["schemas"]["OtherName"][];
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
            /** Total */
            total: number;
        };
        /** Page[PlanItemView] */
        Page_PlanItemView_: {
            /** Items */
            items: components["schemas"]["PlanItemView"][];
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
            /** Total */
            total: number;
        };
        /** Page[PrinterView] */
        Page_PrinterView_: {
            /** Items */
            items: components["schemas"]["PrinterView"][];
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
            /** Total */
            total: number;
        };
        /** Page[ProposalOut] */
        Page_ProposalOut_: {
            /** Items */
            items: components["schemas"]["ProposalOut"][];
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
            /** Total */
            total: number;
        };
        /** Page[RunOut] */
        Page_RunOut_: {
            /** Items */
            items: components["schemas"]["RunOut"][];
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
            /** Total */
            total: number;
        };
        /** Page[SampleOut] */
        Page_SampleOut_: {
            /** Items */
            items: components["schemas"]["SampleOut"][];
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
            /** Total */
            total: number;
        };
        /** Page[SpoolView] */
        Page_SpoolView_: {
            /** Items */
            items: components["schemas"]["SpoolView"][];
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
            /** Total */
            total: number;
        };
        /** Page[StretchView] */
        Page_StretchView_: {
            /** Items */
            items: components["schemas"]["StretchView"][];
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
            /** Total */
            total: number;
        };
        /** Page[TrialOut] */
        Page_TrialOut_: {
            /** Items */
            items: components["schemas"]["TrialOut"][];
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
            /** Total */
            total: number;
        };
        /** Page[TrialPictureOut] */
        Page_TrialPictureOut_: {
            /** Items */
            items: components["schemas"]["TrialPictureOut"][];
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
            /** Total */
            total: number;
        };
        /**
         * PageAction
         * @enum {string}
         */
        PageAction: "print_again" | "archive" | "delete_revision";
        /** PageRevision */
        PageRevision: {
            /**
             * Added At
             * Format: date-time
             */
            added_at: string;
            /** Delete Refusal */
            delete_refusal: string | null;
            fit: components["schemas"]["FitAnswer"] | null;
            /** Has File */
            has_file: boolean;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** In Use After Deleting */
            in_use_after_deleting: string | null;
            /** Is In Use */
            is_in_use: boolean;
            /** Label */
            label: string;
            /** Last Print Material */
            last_print_material: string | null;
            /** Note */
            note: string | null;
            /**
             * Part Id
             * Format: uuid
             */
            part_id: string;
            plates: components["schemas"]["RevisionPlates"] | null;
            /** Prints */
            prints: number;
            /** Prints Cancelled */
            prints_cancelled: number;
            /** Prints Failed */
            prints_failed: number;
            /** Prints Good */
            prints_good: number;
            size: components["schemas"]["SizeOut"];
            status: components["schemas"]["RevisionStatus"];
            /** Version */
            version: number;
            /** View File Id */
            view_file_id: string | null;
            /** View Stored File Id */
            view_stored_file_id: string | null;
        };
        /**
         * PageState
         * @description The rows of "What the Printer page shows per state" (D6). The first that applies.
         * @enum {string}
         */
        PageState: "no_printer" | "paused_by_owner" | "connecting" | "no_free_connection" | "status_lost" | "state_unknown" | "preparing" | "printing" | "paused" | "failed" | "cancelled" | "finished" | "ended_unknown" | "idle";
        /** ParseProblemOut */
        ParseProblemOut: {
            /** Code */
            code: string;
            /** Message */
            message: string;
        };
        /**
         * PartChange
         * @enum {string}
         */
        PartChange: "new" | "same" | "changed_shape";
        /** PartChoiceIn */
        PartChoiceIn: {
            /** Existing Part Id */
            existing_part_id?: string | null;
            kind?: components["schemas"]["PartKind"] | null;
            /** Name */
            name: string;
            /** Object Keys */
            object_keys: string[];
            /** Quantity */
            quantity?: number | null;
        };
        /**
         * PartCount
         * @enum {string}
         */
        PartCount: "one" | "several";
        /** PartCreate */
        PartCreate: {
            /** First Part Name */
            first_part_name?: string | null;
            /** @default needed */
            kind: components["schemas"]["PartKind"];
            /** Name */
            name: string;
            /**
             * Quantity
             * @default 1
             */
            quantity: number;
        };
        /**
         * PartKind
         * @enum {string}
         */
        PartKind: "needed" | "optional" | "test";
        /** PartLine */
        PartLine: {
            /** Asks Fit */
            asks_fit: boolean;
            /** Copies */
            copies: number;
            /** Failed */
            failed: number | null;
            fit: components["schemas"]["FitResult"] | null;
            /** Good */
            good: number | null;
            /** Model Name */
            model_name: string | null;
            /** Part Name */
            part_name: string | null;
            /**
             * Revision Id
             * Format: uuid
             */
            revision_id: string;
            /** Revision Label */
            revision_label: string | null;
        };
        /** PartMerge */
        PartMerge: {
            /**
             * Into Part Id
             * Format: uuid
             */
            into_part_id: string;
        };
        /** PartOrder */
        PartOrder: {
            /** Part Ids */
            part_ids: string[];
        };
        /** PartOut */
        PartOut: {
            /** Best Revision Id */
            best_revision_id: string | null;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Is Proven */
            is_proven: boolean;
            kind: components["schemas"]["PartKind"];
            /** Name */
            name: string | null;
            /** Quantity */
            quantity: number;
            /** Revisions */
            revisions: components["schemas"]["RevisionOut"][];
            /** Version */
            version: number;
        };
        /** PartProposalOut */
        PartProposalOut: {
            change: components["schemas"]["PartChange"];
            confidence: components["schemas"]["Confidence"];
            /** Existing Part Id */
            existing_part_id: string | null;
            kind: components["schemas"]["PartKind"];
            /** Name */
            name: string;
            /** Object Keys */
            object_keys: string[];
            /** Object Names */
            object_names: string[];
            /** Quantity */
            quantity: number;
            /** Reasons */
            reasons: components["schemas"]["ReasonOut"][];
        };
        /** PartRef */
        PartRef: {
            /** Name */
            name: string | null;
            /**
             * Part Id
             * Format: uuid
             */
            part_id: string;
        };
        /**
         * PartRow
         * @description One part of a model with several. Its status follows from its confirmed prints.
         */
        PartRow: {
            /** Failed Prints */
            failed_prints: number;
            /** Filaments */
            filaments: components["schemas"]["Filament"][] | null;
            /** Good Pieces */
            good_pieces: number | null;
            /** Has Unknown Prints */
            has_unknown_prints: boolean;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** In Use */
            in_use: string | null;
            /** In Use Label */
            in_use_label: string | null;
            kind: components["schemas"]["PartKind"];
            /** Name */
            name: string | null;
            /** Next Revision Label */
            next_revision_label: string;
            /** Owner Chose */
            owner_chose: boolean;
            /** Quantity */
            quantity: number;
            /** Shares Colour */
            shares_colour: boolean;
            status: components["schemas"]["RevisionStatus"];
            /** Version */
            version: number;
        };
        /** PartsAnswerIn */
        PartsAnswerIn: {
            /**
             * One Part
             * @default false
             */
            one_part: boolean;
            /**
             * Parts
             * @default []
             */
            parts: components["schemas"]["PartChoiceIn"][];
            /** Version */
            version: number;
        };
        /** PartsBlock */
        PartsBlock: {
            /** Parts */
            parts: components["schemas"]["PartRow"][];
            /** Removed */
            removed: components["schemas"]["ArchivedPart"][];
        };
        /** PartSplit */
        PartSplit: {
            /** First Part Name */
            first_part_name?: string | null;
            /** Name */
            name: string;
            /** Revision Ids */
            revision_ids: string[];
        };
        /**
         * PartStandingOut
         * @description One part with its revision in use, by the rule of D2.
         */
        PartStandingOut: {
            fit: components["schemas"]["FitResult"] | null;
            /** Has Failed */
            has_failed: boolean;
            /** Is Printed */
            is_printed: boolean;
            kind: components["schemas"]["PartKind"];
            /**
             * Part Id
             * Format: uuid
             */
            part_id: string;
            /** Part Name */
            part_name: string | null;
            /** Quantity */
            quantity: number;
            /** Revision Id */
            revision_id: string | null;
            /** Revision Label */
            revision_label: string | null;
            trouble: components["schemas"]["Trouble"] | null;
        };
        /** PartUpdate */
        PartUpdate: {
            /** Archived */
            archived?: boolean | null;
            kind?: components["schemas"]["PartKind"] | null;
            /** Name */
            name?: string | null;
            /** Quantity */
            quantity?: number | null;
            /** Version */
            version: number;
        };
        /** PasswordChanged */
        PasswordChanged: {
            /** Auth Enabled */
            auth_enabled: boolean;
            /** Csrf Token */
            csrf_token?: string | null;
            /** Expires At */
            expires_at?: string | null;
            /** Https Address */
            https_address?: string | null;
            /**
             * Insecure Cookie
             * @default false
             */
            insecure_cookie: boolean;
            /**
             * Insecure Transport
             * @default false
             */
            insecure_transport: boolean;
            /** Other Sessions */
            other_sessions?: number | null;
            /** Restored From */
            restored_from?: string | null;
            /** Sessions Ended */
            sessions_ended?: number | null;
            setup_code_kind?: components["schemas"]["SetupCodeKind"] | null;
            setup_reason?: components["schemas"]["SetupReason"] | null;
            /** Signed In Since */
            signed_in_since?: string | null;
            state: components["schemas"]["SessionStatus"];
        };
        /**
         * PauseLength
         * @description How long Filamentry doesn't look. The printer itself goes on.
         * @enum {string}
         */
        PauseLength: "hour" | "morning" | "until_on";
        /**
         * PhotoChoice
         * @description A photo that was uploaded before (``POST /uploads/print-photos``), or the camera's.
         */
        PhotoChoice: {
            /** Upload Id */
            upload_id?: string | null;
            /**
             * Use Camera Picture
             * @default false
             */
            use_camera_picture: boolean;
        };
        /**
         * PictureGone
         * @enum {string}
         */
        PictureGone: "time" | "owner";
        /**
         * PictureIds
         * @description Exactly these pictures, all of this trial; others are refused.
         */
        PictureIds: {
            /** Picture Ids */
            picture_ids: string[];
        };
        /**
         * PictureKeepingPreview
         * @description What would go at once with another choice.
         */
        PictureKeepingPreview: {
            /** Alerts */
            alerts: number;
            /** Pictures */
            pictures: number;
        };
        /** PictureKeepingRequest */
        PictureKeepingRequest: {
            /** Keep Pictures S */
            keep_pictures_s: number | null;
            /** Version */
            version: number;
        };
        /** PictureKeepingView */
        PictureKeepingView: {
            /** Keep Pictures S */
            keep_pictures_s: number | null;
            /** Version */
            version: number;
        };
        /**
         * PictureOfPrint
         * @enum {string}
         */
        PictureOfPrint: "photo" | "camera" | "model" | "none";
        /**
         * PictureOrigin
         * @description Where a picture came from, stored with it for good. It decides which trial may have it.
         *
         *     The first two have the values of ``AlertPictureOrigin``.
         * @enum {string}
         */
        PictureOrigin: "own_printer" | "recording" | "sample_set" | "owner_file";
        /** PicturesDeleted */
        PicturesDeleted: {
            /** Deleted */
            deleted: number;
            /** In Trial */
            in_trial: number;
        };
        /**
         * PictureView
         * @enum {string}
         */
        PictureView: "all" | "not_labelled" | "skipped" | "left_out";
        /**
         * PlanFacts
         * @description What the accepted plan says about one model.
         */
        PlanFacts: {
            /** Has Started */
            has_started: boolean;
            /**
             * Next Start At
             * Format: date-time
             */
            next_start_at: string;
        };
        /**
         * PlanItemView
         * @description An open project. Nothing is reserved for it.
         */
        PlanItemView: {
            /**
             * Added At
             * Format: date-time
             */
            added_at: string;
            /**
             * Model Id
             * Format: uuid
             */
            model_id: string;
            /** Model Name */
            model_name: string | null;
            /** Plates */
            plates: components["schemas"]["ListedPlateView"][];
            /** Prints Total */
            prints_total: number;
            /** Prints Waiting */
            prints_waiting: number;
            /**
             * Project Id
             * Format: uuid
             */
            project_id: string;
            /** Sets */
            sets: number;
            /** Version */
            version: number;
        };
        /** PlannedSpoolView */
        PlannedSpoolView: {
            approved: components["schemas"]["ApprovedFilament"] | null;
            /** Channel */
            channel: number;
            /**
             * Spool Id
             * Format: uuid
             */
            spool_id: string;
        };
        /** PlateAnswer */
        PlateAnswer: {
            /** Copies */
            copies: number | null;
            /** Duration S */
            duration_s: number | null;
            /** Estimate Stale */
            estimate_stale: boolean;
            /** Grams */
            grams: string | null;
            /** Holds Older Version */
            holds_older_version: boolean;
            /**
             * Model Id
             * Format: uuid
             */
            model_id: string;
            /** Name */
            name: string;
            /** Nozzle Mm */
            nozzle_mm: string | null;
            /**
             * Plate Id
             * Format: uuid
             */
            plate_id: string;
            /** Printer Model */
            printer_model: string | null;
            /** Reserve G */
            reserve_g: string | null;
        };
        /**
         * PlateChoiceOut
         * @description A plate a plain G-code file could be. Reasons are codes.
         */
        PlateChoiceOut: {
            /** Name */
            name: string;
            /**
             * Plate Id
             * Format: uuid
             */
            plate_id: string;
            /** Reasons */
            reasons: string[];
            /** Slicer Plate Id */
            slicer_plate_id: string;
        };
        /** PlateContentModel */
        PlateContentModel: {
            /** Channels */
            channels?: number[] | null;
            /** Copies */
            copies: number;
            /**
             * Revision Id
             * Format: uuid
             */
            revision_id: string;
        };
        /** PlateContentsIn */
        PlateContentsIn: {
            /** Contents */
            contents: components["schemas"]["PlateContentModel"][];
            /** Version */
            version: number;
        };
        /** PlateCopiesIn */
        PlateCopiesIn: {
            /** Copies */
            copies: number;
            /**
             * Part Id
             * Format: uuid
             */
            part_id: string;
        };
        /** PlateFilter */
        PlateFilter: {
            /** Colour Name */
            colour_name?: string | null;
            /** Material */
            material?: string | null;
            /** Max Duration S */
            max_duration_s?: number | null;
            /** Max Grams */
            max_grams?: string | null;
        };
        /** PlateIn */
        PlateIn: {
            /**
             * Channels
             * @default []
             */
            channels: components["schemas"]["ChannelIn"][];
            /**
             * Contents
             * @default []
             */
            contents: components["schemas"]["PlateContentModel"][];
            /** Duration S */
            duration_s?: number | null;
            /**
             * Model Id
             * Format: uuid
             */
            model_id: string;
            /** Name */
            name: string;
            /** Slicer Plate Id */
            slicer_plate_id?: string | null;
            /** Total Grams */
            total_grams?: string | null;
        };
        /** PlateOut */
        PlateOut: {
            /** Beside */
            beside: components["schemas"]["FigureSummaryOut"][];
            /** Channels */
            channels: components["schemas"]["ChannelOut"][];
            /** Choices */
            choices: components["schemas"]["FiguresChoiceOut"][];
            /** Colour Change Waste */
            colour_change_waste: "probably_missing" | null;
            /** Conflicts */
            conflicts: components["schemas"]["EstimateConflictOut"][];
            /** Contents */
            contents: components["schemas"]["PlateContentModel"][];
            /** Contents Known */
            contents_known: boolean;
            /** Duration S */
            duration_s: number | null;
            /** Estimate Id */
            estimate_id: string | null;
            estimate_origin: components["schemas"]["EstimateOrigin"] | null;
            estimate_provenance: components["schemas"]["Provenance"] | null;
            /** Estimate Stale */
            estimate_stale: boolean;
            /** Grams Include Waste */
            grams_include_waste: boolean | null;
            /** Holds Older Version */
            holds_older_version: boolean;
            /** Model File Id */
            model_file_id: string | null;
            /**
             * Model Id
             * Format: uuid
             */
            model_id: string;
            /** Name */
            name: string;
            /** Nozzle Mm */
            nozzle_mm: string | null;
            /**
             * Plate Id
             * Format: uuid
             */
            plate_id: string;
            /** Printer Model */
            printer_model: string | null;
            project: components["schemas"]["PlateProjectOut"] | null;
            /** Project Questions */
            project_questions: components["schemas"]["ProjectQuestionOut"][];
            readiness: components["schemas"]["PlateReadiness"];
            /** Replaced Changes */
            replaced_changes: components["schemas"]["ComparedValueOut"][];
            /** Shape Not Checked */
            shape_not_checked: boolean;
            slice_first: components["schemas"]["SliceFirstOut"] | null;
            /** Slice Id */
            slice_id: string | null;
            /** Slicer Plate Id */
            slicer_plate_id: string;
            /** Slicer Project Id */
            slicer_project_id: string | null;
            state: components["schemas"]["EstimateVerdictOut"] | null;
            /** Total Grams */
            total_grams: string | null;
            /** Unassigned Objects */
            unassigned_objects: string[];
            /** Version */
            version: number;
        };
        /**
         * PlateOutcomeOut
         * @description What adding the file does to one plate.
         */
        PlateOutcomeOut: {
            after: components["schemas"]["FiguresOut"] | null;
            /** Becomes Project */
            becomes_project: boolean;
            before: components["schemas"]["FiguresOut"] | null;
            /** Colour Change Waste */
            colour_change_waste: "probably_missing" | null;
            /** For Filaments */
            for_filaments: components["schemas"]["FilamentChoiceModel"][] | null;
            /** Is In File */
            is_in_file: boolean;
            /** Key */
            key: string;
            /** Name */
            name: string;
            /** Number */
            number: string;
            place: components["schemas"]["PlatePlace"];
            /** Plate Id */
            plate_id: string | null;
            /** Shape Not Checked */
            shape_not_checked: boolean;
            verdict: components["schemas"]["EstimateVerdictOut"] | null;
        };
        /**
         * PlatePlace
         * @description What happens to the figures that a file brings to a plate.
         * @enum {string}
         */
        PlatePlace: "in_use" | "beside" | "new_plate" | "kept";
        /** PlateProjectOut */
        PlateProjectOut: {
            /** Gone */
            gone: ("deleted" | "moved") | null;
            /**
             * Model File Id
             * Format: uuid
             */
            model_file_id: string;
            /** Reason */
            reason: string;
            saved_at: components["schemas"]["DateInFileOut"] | null;
        };
        /**
         * PlateReadiness
         * @description Different states on purpose: a saved model, a usable estimate and a real slice.
         * @enum {string}
         */
        PlateReadiness: "no_estimate" | "partial" | "estimated" | "sliced";
        /** PlateRef */
        PlateRef: {
            /** Name */
            name: string;
            /** Number */
            number: string;
            /**
             * Plate Id
             * Format: uuid
             */
            plate_id: string;
        };
        /** PreferredState */
        PreferredState: {
            /** Preferred */
            preferred: boolean;
        };
        /** PreviewOut */
        PreviewOut: {
            /** Groups */
            groups: components["schemas"]["GroupModel"][];
        };
        /**
         * PreviewState
         * @enum {string}
         */
        PreviewState: "ready" | "making" | "failed" | "unreadable" | "link_only" | "no_file" | "no_preview";
        /**
         * PreviewVersion
         * @description Of the 3D view: ``LIGHT`` can leave triangles out, so that a phone can show it.
         * @enum {string}
         */
        PreviewVersion: "light" | "full";
        /** PrintAlert */
        PrintAlert: {
            /**
             * Alert Id
             * Format: uuid
             */
            alert_id: string;
            problem: components["schemas"]["DetectionKind"] | null;
        };
        /**
         * PrintButton
         * @enum {string}
         */
        PrintButton: "print_again" | "plan_a_print";
        /**
         * PrintChange
         * @description What happens to a running or unconfirmed print.
         * @enum {string}
         */
        PrintChange: "moves" | "joins" | "asks";
        /** PrintCheck */
        PrintCheck: {
            /**
             * Attempt Id
             * Format: uuid
             */
            attempt_id: string;
            /** Checked Samples */
            checked_samples: number;
            /** Detector */
            detector: string;
            /** Expected Samples */
            expected_samples: number;
            /** Frame At */
            frame_at: string | null;
            /** Frame Is Old */
            frame_is_old: boolean;
            /** Label */
            label: string | null;
            /** Possible Issues */
            possible_issues: string[];
            /**
             * Printer Id
             * Format: uuid
             */
            printer_id: string;
        };
        /**
         * PrintCheckOut
         * @description ``print_check_rules.PrintCheck`` with the facts it was made from.
         */
        PrintCheckOut: {
            about: components["schemas"]["AnswerLink"] | null;
            coverage: components["schemas"]["PrintCoverageOut"] | null;
            /** Earlier Problems */
            earlier_problems: components["schemas"]["CheckedProblem"][];
            /** Has Picture */
            has_picture: boolean;
            /** May Say Nothing Unusual */
            may_say_nothing_unusual: boolean;
            /** Not Checked Since */
            not_checked_since: string | null;
            /** Nothing New Since */
            nothing_new_since: string | null;
            /** Open Problems */
            open_problems: components["schemas"]["CheckedProblem"][];
            /** Picture Taken At */
            picture_taken_at: string | null;
            printer: components["schemas"]["PrinterReport"];
            title: components["schemas"]["PrintCheckTitle"];
        };
        /**
         * PrintCheckTitle
         * @enum {string}
         */
        PrintCheckTitle: "no_printer" | "printer_failure" | "nothing_printing" | "no_contact" | "printer_unknown" | "paused" | "possible_problem" | "only_camera" | "no_picture" | "old_picture" | "not_checked" | "checking_stopped" | "something_seen" | "nothing_new" | "nothing_seen";
        /**
         * PrintCoverageOut
         * @description ``coverage_rules.PrintCoverage``. Nobody else works out a percentage.
         */
        PrintCoverageOut: {
            /**
             * Attempt Id
             * Format: uuid
             */
            attempt_id: string;
            /** Checked */
            checked: number;
            /**
             * Claim
             * @enum {string}
             */
            claim: "of_print" | "while_it_printed" | "so_far" | "until_last_status" | "since_first_status";
            /** Counted Until */
            counted_until: string | null;
            /** End Known */
            end_known: boolean;
            /** Expected */
            expected: number;
            /** Is Demo */
            is_demo: boolean;
            /** Last Checked At */
            last_checked_at: string | null;
            /** Missed */
            missed: components["schemas"]["MissedLooks"][];
            /** Nothing Seen */
            nothing_seen: boolean;
            /** Paused S */
            paused_s: number;
            /** Pauses */
            pauses: number;
            /** Percent */
            percent: number | null;
            /** Reached Without Alert */
            reached_without_alert: number;
            /** Start Known */
            start_known: boolean;
            /** Stretches */
            stretches: components["schemas"]["CoverageStretch"][];
        };
        /**
         * PrintedWithin
         * @description Counted in local days, today included.
         * @enum {string}
         */
        PrintedWithin: "7" | "30" | "older" | "never";
        /**
         * PrintEnd
         * @enum {string}
         */
        PrintEnd: "running" | "ended" | "not_known";
        /**
         * PrinterKnows
         * @description The printer's own report, with its age. ``state`` None: it never gave one.
         */
        PrinterKnows: {
            /** Is Fresh */
            is_fresh: boolean;
            /** Percent */
            percent: number | null;
            /** Reported At */
            reported_at: string | null;
            /** State */
            state: string | null;
        };
        /** PrinterPage */
        PrinterPage: {
            /** Earlier */
            earlier: components["schemas"]["AttemptView"][];
            /** Error Code */
            error_code: string | null;
            headline: components["schemas"]["AttemptView"] | null;
            last_end: components["schemas"]["EndView"] | null;
            last_known: components["schemas"]["LastReadings"] | null;
            /** Needs You */
            needs_you: number;
            needs_you_print: components["schemas"]["AttemptView"] | null;
            /** Needs You Spools */
            needs_you_spools: components["schemas"]["filamentry__printer__result_contracts__SpoolRef"][];
            printer: components["schemas"]["PrinterView"] | null;
            /** Progress Pct */
            progress_pct: number | null;
            state: components["schemas"]["PageState"];
            /** Watching Paused Until */
            watching_paused_until: string | null;
        };
        /** PrinterReport */
        PrinterReport: {
            /** Ended At */
            ended_at: string | null;
            /** Is Fresh */
            is_fresh: boolean;
            /** Last Status At */
            last_status_at: string | null;
            /** Percent */
            percent: number | null;
            says: components["schemas"]["PrinterSays"];
        };
        /**
         * PrinterSays
         * @description The state in the last status, or why there is none.
         * @enum {string}
         */
        PrinterSays: "printing" | "paused" | "failed" | "idle" | "unknown" | "connecting" | "not_watching";
        /**
         * PrinterSource
         * @description Which printer the app follows. ``demo`` is the recorded demo, ``cc2`` the owner's own.
         * @enum {string}
         */
        PrinterSource: "demo" | "cc2" | "off";
        /**
         * PrinterStatus
         * @enum {string}
         */
        PrinterStatus: "idle" | "preparing" | "printing" | "paused" | "finished" | "failed" | "cancelled" | "unknown";
        /** PrinterView */
        PrinterView: {
            /** Active Attempt Id */
            active_attempt_id: string | null;
            bed_c: components["schemas"]["Reading_float_"];
            camera: components["schemas"]["CameraView"];
            /** Capabilities */
            capabilities: {
                [key: string]: components["schemas"]["CapabilitySupport"];
            };
            channels: components["schemas"]["Reading_list_ObservedChannel__"];
            /** Configured */
            configured: boolean;
            connection: components["schemas"]["ConnectionView"];
            /** Display Name */
            display_name: string;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Is Demo */
            is_demo: boolean;
            /** Job Label */
            job_label: string | null;
            last_known: components["schemas"]["LastKnown"] | null;
            /** Monitoring Paused */
            monitoring_paused: boolean;
            /**
             * Now
             * Format: date-time
             */
            now: string;
            nozzle_c: components["schemas"]["Reading_float_"];
            /** Printer Eta At */
            printer_eta_at: string | null;
            progress_pct: components["schemas"]["Reading_float_"];
            /** Provider */
            provider: string;
            remaining_s: components["schemas"]["Reading_int_"];
            /** Simulated */
            simulated: boolean;
            status: components["schemas"]["Reading_PrinterStatus_"];
            /** Verified Hardware */
            verified_hardware: boolean;
        };
        /** PrintEvidence */
        PrintEvidence: {
            /** Finished At */
            finished_at: string | null;
            /** Grams */
            grams: string | null;
            /** Material */
            material: string | null;
            outcome: components["schemas"]["PrintOutcome"];
        };
        /** PrintFacts */
        PrintFacts: {
            running: components["schemas"]["RunningPrint"] | null;
            /** To Confirm */
            to_confirm: number;
        };
        /**
         * PrintInQuestion
         * @description ``can_have_ended``: the status isn't fresh, so "After it ended" is an answer too.
         *
         *     ``is_certain`` false: it may be using this spool. ``has_estimate``: only that much is held.
         */
        PrintInQuestion: {
            /**
             * Attempt Id
             * Format: uuid
             */
            attempt_id: string;
            /** Can Have Ended */
            can_have_ended: boolean;
            /** Has Estimate */
            has_estimate: boolean;
            /** Is Certain */
            is_certain: boolean;
            /** Name */
            name: string | null;
            /** Result Known */
            result_known: boolean;
            /** Same Print Open */
            same_print_open: boolean;
            /** Started At */
            started_at: string | null;
        };
        /**
         * PrintInTheWay
         * @description One print that keeps whole spools from new plates; the page makes one sentence of it.
         *
         *     ``spools`` surely gave filament to it, and ``may_use`` only may have. ``unknown_slot``: nobody
         *     knows what was in that slot; null while the slot isn't known either, or when every spool is.
         */
        PrintInTheWay: {
            /**
             * Attempt Id
             * Format: uuid
             */
            attempt_id: string;
            /** Has Unknown Spool */
            has_unknown_spool: boolean;
            /** May Use */
            may_use: components["schemas"]["SpoolRefOut"][];
            /** Name */
            name: string | null;
            phase: components["schemas"]["HoldPhase"];
            /** Spools */
            spools: components["schemas"]["SpoolRefOut"][];
            unknown_slot: components["schemas"]["SlotRefOut"] | null;
        };
        /**
         * PrintOfAlert
         * @description Whether the print of an alert still runs, and how it ended by the printer. What the owner
         *     noted is ``result_noted``.
         */
        PrintOfAlert: {
            /** Ended After */
            ended_after: string | null;
            /** Ended By */
            ended_by: string | null;
            state: components["schemas"]["AttemptState"];
        };
        /**
         * PrintOrder
         * @enum {string}
         */
        PrintOrder: "newest" | "oldest" | "longest" | "most_filament";
        /** PrintOut */
        PrintOut: {
            /** Attempt Id */
            attempt_id: string | null;
            /** Colour Name */
            colour_name: string | null;
            /** Copies */
            copies: number | null;
            /** Copies Failed */
            copies_failed: number | null;
            /** Copies Good */
            copies_good: number | null;
            /** Duration S */
            duration_s: number | null;
            /** Finished At */
            finished_at: string | null;
            /** Grams */
            grams: string | null;
            grams_provenance: components["schemas"]["Provenance"] | null;
            /** Material */
            material: string | null;
            /** Notes */
            notes: string | null;
            outcome: components["schemas"]["PrintOutcome"];
            /** Plate Grams */
            plate_grams: string | null;
            /** Printer Name */
            printer_name: string | null;
            /** Revision Id */
            revision_id: string | null;
            /** Simulated */
            simulated: boolean;
        };
        /**
         * PrintOutcome
         * @enum {string}
         */
        PrintOutcome: "success" | "failed" | "cancelled" | "unknown";
        /**
         * PrintPage
         * @description One print. ``cost`` is in the currency of the settings.
         */
        PrintPage: {
            attempt: components["schemas"]["AttemptView"];
            /** Cost */
            cost: string | null;
            /** Cost Is Estimate */
            cost_is_estimate: boolean;
            /** Cost Is Minimum */
            cost_is_minimum: boolean;
            /** Duration Is Minimum */
            duration_is_minimum: boolean;
            /** Duration S */
            duration_s: number | null;
            end: components["schemas"]["EndView"];
            /** Last Seen At */
            last_seen_at: string | null;
            /** Model Id */
            model_id: string | null;
            /** Model Name */
            model_name: string | null;
            picture: components["schemas"]["PictureOfPrint"];
            /** Progress Pct */
            progress_pct: number | null;
            /** Slots At Start */
            slots_at_start: components["schemas"]["SlotAtStart"][];
            start_is: components["schemas"]["StartKnown"] | null;
            /** Started After */
            started_after: string | null;
        };
        /** PrintRef */
        PrintRef: {
            /**
             * Attempt Id
             * Format: uuid
             */
            attempt_id: string;
            end: components["schemas"]["PrintEnd"];
            /** Name */
            name: string | null;
        };
        /**
         * PrintResult
         * @description How a print ended, in the words of the result form.
         * @enum {string}
         */
        PrintResult: "good" | "partly_good" | "failed" | "cancelled" | "unknown";
        /** PrintRow */
        PrintRow: {
            /**
             * Attempt Id
             * Format: uuid
             */
            attempt_id: string;
            /** Copies */
            copies: number | null;
            /** Does Not Fit */
            does_not_fit: boolean;
            /** Duration Is Minimum */
            duration_is_minimum: boolean;
            /** Duration S */
            duration_s: number | null;
            end: components["schemas"]["EndView"];
            /** Good */
            good: number | null;
            /** Is By Hand */
            is_by_hand: boolean;
            /** Is Demo */
            is_demo: boolean;
            /** Is Imported */
            is_imported: boolean;
            /** Is Possibly The Same */
            is_possibly_the_same: boolean;
            /** Model Id */
            model_id: string | null;
            /** Model Name */
            model_name: string | null;
            /** Name */
            name: string | null;
            /** Needs You */
            needs_you: boolean;
            /** Part Names */
            part_names: string[];
            /** Plate Id */
            plate_id: string | null;
            reported: components["schemas"]["AttemptState"];
            result: components["schemas"]["OwnerResult"] | null;
            /** Spools */
            spools: components["schemas"]["filamentry__printer__result_contracts__SpoolRef"][];
            /** Started At */
            started_at: string | null;
            /** Used G */
            used_g: string | null;
            /** Used Is Minimum */
            used_is_minimum: boolean;
        };
        /** PrintsPage */
        PrintsPage: {
            /** Items */
            items: components["schemas"]["PrintRow"][];
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
            /** Total */
            total: number;
            totals: components["schemas"]["PrintTotals"];
        };
        /**
         * PrintsToConfirm
         * @description Newest end first, an unknown end last.
         */
        PrintsToConfirm: {
            /** Already Weighed */
            already_weighed: components["schemas"]["filamentry__printer__result_contracts__SpoolRef"][];
            /** Needs Number */
            needs_number: components["schemas"]["WaitingPrint"][];
            /** Releases */
            releases: components["schemas"]["SpoolGrams"][];
            /** Takes */
            takes: components["schemas"]["SpoolGrams"][];
            /** With Estimate */
            with_estimate: components["schemas"]["WaitingPrint"][];
        };
        /**
         * PrintTotals
         * @description Per filter, whatever else is chosen.
         */
        PrintTotals: {
            /** By Hand */
            by_hand: number;
            /** Needs You */
            needs_you: number;
            /** Results */
            results: {
                [key: string]: number;
            };
            /** To Confirm */
            to_confirm: number;
            /** Without Model */
            without_model: number;
        };
        /**
         * Problem
         * @description What every failed request returns. ``detail`` is a sentence the owner can act on.
         *
         *     ``about_key`` is true when this answer settles the request's ``Idempotency-Key``: nothing was
         *     saved under it and nothing ever will be. False means that the answer proves nothing about an
         *     earlier try with the key, so the page looks it up.
         */
        Problem: {
            /**
             * About Key
             * @default false
             */
            about_key: boolean;
            /** Code */
            code: string;
            /**
             * Context
             * @default {}
             */
            context: {
                [key: string]: unknown;
            };
            /** Correlation Id */
            correlation_id?: string | null;
            /** Detail */
            detail: string;
            /**
             * Errors
             * @default []
             */
            errors: components["schemas"]["FieldProblem"][];
            /** Status */
            status: number;
            /** Title */
            title: string;
            /**
             * Type
             * @default about:blank
             */
            type: string;
        };
        /** ProjectAnswerIn */
        ProjectAnswerIn: {
            /** Is New File */
            is_new_file: boolean;
            /**
             * New File Id
             * Format: uuid
             */
            new_file_id: string;
        };
        /** ProjectCandidateOut */
        ProjectCandidateOut: {
            /** Display Name */
            display_name: string;
            /**
             * Model Id
             * Format: uuid
             */
            model_id: string;
            /**
             * Project Id
             * Format: uuid
             */
            project_id: string;
            /** Reasons */
            reasons: string[];
            /** Score */
            score: number;
        };
        /**
         * ProjectChoice
         * @enum {string}
         */
        ProjectChoice: "new" | "here" | "later";
        /** ProjectOfPlate */
        ProjectOfPlate: {
            /**
             * Plate Id
             * Format: uuid
             */
            plate_id: string;
            /** Plate Name */
            plate_name: string;
        };
        /** ProjectPartsIn */
        ProjectPartsIn: {
            /** Parts */
            parts: components["schemas"]["PartChoiceIn"][];
        };
        /** ProjectQuestionOut */
        ProjectQuestionOut: {
            /** Here File Id */
            here_file_id: string | null;
            /**
             * New File Id
             * Format: uuid
             */
            new_file_id: string;
            /**
             * Plate Id
             * Format: uuid
             */
            plate_id: string;
        };
        /**
         * ProposalKind
         * @enum {string}
         */
        ProposalKind: "tag" | "summary" | "description" | "search_filter";
        /** ProposalOut */
        ProposalOut: {
            /** Accepted Value */
            accepted_value: {
                [key: string]: unknown;
            } | null;
            /** Automatic */
            automatic: boolean;
            /** Based On */
            based_on: {
                [key: string]: unknown;
            };
            /** Correlation Id */
            correlation_id: string;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Decided At */
            decided_at: string | null;
            /** Evidence */
            evidence: {
                [key: string]: unknown;
            };
            /** Existing Tag */
            existing_tag: string | null;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            kind: components["schemas"]["ProposalKind"];
            /** Message */
            message?: string | null;
            /** Model Id */
            model_id: string | null;
            /** Model Name */
            model_name: string | null;
            /** Model Version */
            model_version: string | null;
            provider_kind: components["schemas"]["ProviderKind"];
            /**
             * Run Id
             * Format: uuid
             */
            run_id: string;
            /** Sample */
            sample: boolean;
            status: components["schemas"]["ProposalStatus"];
            /** Value */
            value: {
                [key: string]: unknown;
            };
        };
        /**
         * ProposalStatus
         * @enum {string}
         */
        ProposalStatus: "pending" | "accepted" | "rejected" | "undone" | "superseded";
        /**
         * Provenance
         * @description Origin of a quantity or fact. Kept beside the value, never merged into it.
         * @enum {string}
         */
        Provenance: "measured" | "manual" | "slicer" | "historical" | "predicted" | "observed" | "simulated";
        /**
         * ProviderKind
         * @enum {string}
         */
        ProviderKind: "off" | "fake" | "openai_compatible";
        /**
         * QuestionCode
         * @description One per question page of D3. The first eight say where the file belongs.
         * @enum {string}
         */
        QuestionCode: "same_file" | "same_project" | "same_shape" | "close_shape" | "shape_for_model" | "which_plate" | "saved_link" | "which_model" | "plate_per_file" | "which_part" | "new_plate_contents" | "which_project" | "shape_sliced" | "keep_or_new_figures" | "tick_sliced_as_now";
        /** QuestionFilters */
        QuestionFilters: {
            /** Filters */
            filters: components["schemas"]["ChosenFilter"][];
            /** Taken For */
            taken_for: components["schemas"]["WordTakenFor"][];
            /** Unused Words */
            unused_words: string[];
        };
        /**
         * QuestionKind
         * @enum {string}
         */
        QuestionKind: "belongs_to" | "new_revision" | "parts";
        /**
         * QuestionOutcome
         * @enum {string}
         */
        QuestionOutcome: "answer" | "filters" | "print_check" | "change" | "suggest_tags" | "which_one" | "no_source" | "printer_command" | "not_about_the_app" | "unusable_reply" | "too_late" | "no_answer" | "cancelled" | "sample_only" | "no_sample_answer" | "no_longer_kept";
        /** QuestionRequest */
        QuestionRequest: {
            /**
             * Is Chosen
             * @default false
             */
            is_chosen: boolean;
            /** Question */
            question: string;
            /** Replaces Run Id */
            replaces_run_id?: string | null;
            subject?: components["schemas"]["QuestionSubject"] | null;
        };
        /** QuestionSubject */
        QuestionSubject: {
            /**
             * Id
             * Format: uuid
             */
            id: string;
            kind: components["schemas"]["SubjectKind"];
        };
        /** Reading[float] */
        Reading_float_: {
            /** Observed At */
            observed_at?: string | null;
            provenance?: components["schemas"]["Provenance"] | null;
            state: components["schemas"]["SignalState"];
            /** Value */
            value?: number | null;
        };
        /** Reading[int] */
        Reading_int_: {
            /** Observed At */
            observed_at?: string | null;
            provenance?: components["schemas"]["Provenance"] | null;
            state: components["schemas"]["SignalState"];
            /** Value */
            value?: number | null;
        };
        /** Reading[list[ObservedChannel]] */
        Reading_list_ObservedChannel__: {
            /** Observed At */
            observed_at?: string | null;
            provenance?: components["schemas"]["Provenance"] | null;
            state: components["schemas"]["SignalState"];
            /** Value */
            value?: components["schemas"]["ObservedChannel"][] | null;
        };
        /** Reading[PrinterStatus] */
        Reading_PrinterStatus_: {
            /** Observed At */
            observed_at?: string | null;
            provenance?: components["schemas"]["Provenance"] | null;
            state: components["schemas"]["SignalState"];
            value?: components["schemas"]["PrinterStatus"] | null;
        };
        /**
         * ReadingRequest
         * @description Give ``gross_g`` (the weight on the scale) or ``rough_net_g`` (an estimate), not both.
         */
        ReadingRequest: {
            /** Gross G */
            gross_g?: string | null;
            /** Measured At */
            measured_at?: string | null;
            /** Rough Net G */
            rough_net_g?: string | null;
            /** Tare G */
            tare_g?: string | null;
        };
        /**
         * Reason
         * @description Why a model matched: the text in which words were found, and where.
         */
        Reason: {
            /** Field */
            field: string;
            /** Part Id */
            part_id?: string | null;
            /** Ranges */
            ranges: components["schemas"]["TextRange"][];
            /** Text */
            text: string;
        };
        /** ReasonOut */
        ReasonOut: {
            code: components["schemas"]["filamentry__imports__grouping__ReasonCode"];
            /** Count */
            count: number;
        };
        /** RecentSearch */
        RecentSearch: {
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Text */
            text: string;
        };
        /** Refusal */
        Refusal: {
            /** Code */
            code: string;
            /** Detail */
            detail: string;
        };
        /** RejectedFileOut */
        RejectedFileOut: {
            /** Code */
            code: string;
            /** Detail */
            detail: string;
            /** File Name */
            file_name: string;
        };
        /** RelatedAlert */
        RelatedAlert: {
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /**
             * Started At
             * Format: date-time
             */
            started_at: string;
            /** Title */
            title: string;
        };
        /**
         * RelatedAnswer
         * @description The answer to "Looks like another model", once per pair.
         * @enum {string}
         */
        RelatedAnswer: "linked" | "not_related";
        /** RelatedForm */
        RelatedForm: {
            answer: components["schemas"]["RelatedAnswer"];
        };
        /** RelatedModel */
        RelatedModel: {
            /** Is Archived */
            is_archived: boolean;
            /**
             * Model Id
             * Format: uuid
             */
            model_id: string;
            /** Model Name */
            model_name: string;
        };
        /**
         * ReservationState
         * @description ``held -> awaiting_settlement -> consumed | released``, or ``held -> released``.
         *
         *     A run that ended keeps its full reservation until the owner confirms the usage, so filament
         *     that may be gone is never shown as free. What-if plans hold nothing.
         * @enum {string}
         */
        ReservationState: "held" | "awaiting_settlement" | "consumed" | "released";
        /** RestatedReadingView */
        RestatedReadingView: {
            /**
             * Gross G
             * Format: decimal
             * @example 12.5
             */
            gross_g: string;
            /**
             * Measured At
             * Format: date-time
             */
            measured_at: string;
            /**
             * Net G
             * Format: decimal
             * @example 12.5
             */
            net_g: string;
            /** Previous Net G */
            previous_net_g: string | null;
            /**
             * Weigh In Id
             * Format: uuid
             */
            weigh_in_id: string;
        };
        /** RestoreOut */
        RestoreOut: {
            /** Backup At */
            backup_at: string | null;
            /** Backup Name */
            backup_name: string;
            /**
             * Ended At
             * Format: date-time
             */
            ended_at: string;
            outcome: components["schemas"]["RestoreOutcome"];
            problem: components["schemas"]["RestoreProblem"] | null;
        };
        /**
         * RestoreOutcome
         * @enum {string}
         */
        RestoreOutcome: "restored" | "stopped";
        /**
         * RestoreProblem
         * @description Why a restore stopped. ``scripts/restore`` hands these words over.
         * @enum {string}
         */
        RestoreProblem: "not_finished_backup" | "file_damaged" | "newer_version" | "no_room" | "database" | "file_copy" | "did_not_start" | "stopped";
        /**
         * ResultChoice
         * @description A ``PrintResult`` of the newest print, or no print at all.
         * @enum {string}
         */
        ResultChoice: "good" | "partly_good" | "failed" | "cancelled" | "unknown" | "never";
        /** ResultEffect */
        ResultEffect: {
            /** Held Unknown Spool */
            held_unknown_spool: boolean;
            is_saved_as: components["schemas"]["SavedAs"];
            /** Plan */
            plan?: null;
            /** Spools */
            spools: components["schemas"]["SpoolEffect"][];
        };
        /**
         * ResultFormFacts
         * @description Everything the form is filled with. ``basis`` goes back with the save.
         */
        ResultFormFacts: {
            /** Attempt Id */
            attempt_id: string | null;
            /** Basis */
            basis: string;
            /** Camera Picture */
            camera_picture: boolean;
            /** Can Weigh */
            can_weigh: boolean;
            end: components["schemas"]["EndView"];
            /** Is Demo */
            is_demo: boolean;
            /** Lines */
            lines: components["schemas"]["FormLine"][];
            /** Parts */
            parts: components["schemas"]["PartLine"][];
            proposal: components["schemas"]["SavedResult"] | null;
            said: components["schemas"]["Said"];
            same_print: components["schemas"]["SamePrintQuestion"] | null;
            saved: components["schemas"]["SavedResult"] | null;
            /** Unrecognised Objects */
            unrecognised_objects: string[];
            /** Version */
            version: number | null;
        };
        /**
         * ResultLayout
         * @enum {string}
         */
        ResultLayout: "one" | "several" | "some_words" | "none";
        /**
         * ReviewOut
         * @description Everything a review page shows about where the file goes and what that does.
         */
        ReviewOut: {
            /** Can Save */
            can_save: boolean;
            /** Outcome Key */
            outcome_key: string;
            /** Parts */
            parts: components["schemas"]["PartProposalOut"][];
            /** Plates */
            plates: components["schemas"]["PlateOutcomeOut"][];
            /** Problem Code */
            problem_code?: string | null;
            /** Questions */
            questions: components["schemas"]["filamentry__imports__schemas_adding__QuestionOut"][];
            /** Revisions */
            revisions: components["schemas"]["RevisionOutcomeOut"][];
            /**
             * Ticks Cleared
             * @default false
             */
            ticks_cleared: boolean;
            /** Waiting For */
            waiting_for: components["schemas"]["WaitingFor"][];
        };
        /**
         * RevisionAction
         * @enum {string}
         */
        RevisionAction: "new_revision" | "new_part" | "same";
        /** RevisionAnswerIn */
        RevisionAnswerIn: {
            action: components["schemas"]["RevisionAction"];
            /** Existing Part Name */
            existing_part_name?: string | null;
            /**
             * Part Ids
             * @default []
             */
            part_ids: string[];
            /** Part Name */
            part_name?: string | null;
            /** Version */
            version: number;
        };
        /** RevisionComparison */
        RevisionComparison: {
            /** Changes */
            changes: string[];
            fit: components["schemas"]["FitResult"];
            /** Label */
            label: string;
            /** Notes */
            notes: string | null;
            /** Part Name */
            part_name: string | null;
            /** Prints */
            prints: components["schemas"]["PrintEvidence"][];
            /**
             * Revision Id
             * Format: uuid
             */
            revision_id: string;
            /** Sizes */
            sizes: string[];
        };
        /** RevisionCreate */
        RevisionCreate: {
            /** @default untested */
            fit: components["schemas"]["FitResult"];
            /** Label */
            label: string;
            /** Notes */
            notes?: string | null;
            /** Use Now */
            use_now?: boolean | null;
        };
        /** RevisionEvidence */
        RevisionEvidence: {
            fit: components["schemas"]["FitResult"];
            /** Label */
            label: string;
            /** Notes */
            notes: string | null;
            /** Part Name */
            part_name: string | null;
            /**
             * Revision Id
             * Format: uuid
             */
            revision_id: string;
        };
        /** RevisionOut */
        RevisionOut: {
            /**
             * Added At
             * Format: date-time
             */
            added_at: string;
            /** Archived */
            archived: boolean;
            copies: components["schemas"]["Copies"];
            /** Files */
            files: components["schemas"]["FileOut"][];
            fit: components["schemas"]["FitResult"];
            /** Fit Records */
            fit_records: components["schemas"]["FitOut"][];
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Is Best */
            is_best: boolean;
            /** Is Preferred */
            is_preferred: boolean;
            /** Is Proven */
            is_proven: boolean;
            /** Label */
            label: string;
            /** Notes */
            notes: string | null;
            /**
             * Part Id
             * Format: uuid
             */
            part_id: string;
            /** Prints */
            prints: components["schemas"]["PrintOut"][];
            /** Version */
            version: number;
        };
        /**
         * RevisionOutcomeOut
         * @description A revision that the file adds, and which one its part uses afterwards.
         */
        RevisionOutcomeOut: {
            /** In Use Label */
            in_use_label: string | null;
            /** Is In Use */
            is_in_use: boolean;
            /** Is New Part */
            is_new_part: boolean;
            /** Label */
            label: string;
            /** Part Name */
            part_name: string | null;
        };
        /** RevisionPlates */
        RevisionPlates: {
            /** Count */
            count: number;
            grams: components["schemas"]["EstimatedGrams"];
        };
        /**
         * RevisionStatus
         * @description The status on a card, the first that applies (D2, "Fit result").
         * @enum {string}
         */
        RevisionStatus: "fits" | "poor_fit" | "print_failed" | "not_checked";
        /** RevisionUpdate */
        RevisionUpdate: {
            /** Archived */
            archived: boolean;
            /** Label */
            label: string;
            /** Notes */
            notes: string | null;
            /** Version */
            version: number;
        };
        /**
         * RevisionWords
         * @description How a new revision is called. ``use_now`` is the answer to "Use this one from now on".
         *
         *     False: it is added beside the one in use. Null: the owner left the box as it was, so it comes
         *     into use unless he chose another one himself or another one fits.
         */
        RevisionWords: {
            /** Label */
            label?: string | null;
            /** Note */
            note?: string | null;
            /** Use Now */
            use_now?: boolean | null;
        };
        /** RowDifference */
        RowDifference: {
            /** Differences */
            differences: components["schemas"]["Difference"][];
            row: components["schemas"]["ComparedRow"];
        };
        /**
         * RunButton
         * @enum {string}
         */
        RunButton: "cancel" | "try_again" | "continue" | "details";
        /** RunDetails */
        RunDetails: {
            /**
             * Asked At
             * Format: date-time
             */
            asked_at: string;
            button: components["schemas"]["RunButton"];
            button_off: components["schemas"]["AiBlock"] | null;
            /** Came Of It */
            came_of_it: string | null;
            /** Done */
            done: number | null;
            /** Drops At */
            drops_at: string | null;
            /** Finished At */
            finished_at: string | null;
            /** First Try Id */
            first_try_id: string | null;
            /** Id */
            id: string | null;
            /** Items */
            items: components["schemas"]["RunItemOut"][];
            /** Model Name */
            model_name: string | null;
            /** Place */
            place: number | null;
            result: components["schemas"]["RunResultLink"] | null;
            /** Sample */
            sample: boolean;
            sort: components["schemas"]["RunSort"];
            /** Started At */
            started_at: string | null;
            started_by: components["schemas"]["RunStarter"] | null;
            status: components["schemas"]["RunStatus"];
            /** Stop Reason */
            stop_reason: string | null;
            subject: components["schemas"]["RunSubject"] | null;
            /** Took S */
            took_s: number | null;
            /** Total */
            total: number | null;
            /** Used */
            used: components["schemas"]["UsedThings"][];
        };
        /** RunItemOut */
        RunItemOut: {
            /**
             * Model Id
             * Format: uuid
             */
            model_id: string;
            /** Name */
            name: string | null;
            /** Reason */
            reason: string | null;
            state: components["schemas"]["RunItemState"];
        };
        /**
         * RunItemState
         * @enum {string}
         */
        RunItemState: "waiting" | "done" | "not_done";
        /** RunList */
        RunList: {
            /** Runs */
            runs: components["schemas"]["RunOut"][];
        };
        /** RunningPrint */
        RunningPrint: {
            /**
             * Attempt Id
             * Format: uuid
             */
            attempt_id: string;
            /** Name */
            name: string | null;
            progress_pct: components["schemas"]["Reading_float_"];
        };
        /** RunOut */
        RunOut: {
            /** Correlation Id */
            correlation_id: string;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Error */
            error: string | null;
            /** Error Code */
            error_code: string | null;
            feature: components["schemas"]["Feature"];
            /** Finished At */
            finished_at: string | null;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Inputs */
            inputs: {
                [key: string]: unknown;
            };
            /** Model Id */
            model_id: string | null;
            /** Model Name */
            model_name: string | null;
            provider_kind: components["schemas"]["ProviderKind"];
            /** Retry Of */
            retry_of: string | null;
            /** Sample */
            sample: boolean;
            /** Started At */
            started_at: string | null;
            status: components["schemas"]["RunStatus"];
        };
        /**
         * RunResultLink
         * @enum {string}
         */
        RunResultLink: "answer" | "filters" | "change" | "tags" | "description";
        /** RunRow */
        RunRow: {
            /**
             * Asked At
             * Format: date-time
             */
            asked_at: string;
            button: components["schemas"]["RunButton"];
            button_off: components["schemas"]["AiBlock"] | null;
            /** Done */
            done: number | null;
            /** Finished At */
            finished_at: string | null;
            /** Id */
            id: string | null;
            /** Place */
            place: number | null;
            /** Sample */
            sample: boolean;
            sort: components["schemas"]["RunSort"];
            /** Started At */
            started_at: string | null;
            status: components["schemas"]["RunStatus"];
            /** Stop Reason */
            stop_reason: string | null;
            subject: components["schemas"]["RunSubject"] | null;
            /** Total */
            total: number | null;
        };
        /**
         * RunSort
         * @enum {string}
         */
        RunSort: "question" | "tags" | "description" | "camera_checks" | "trial" | "meaning";
        /** RunsPutBack */
        RunsPutBack: {
            /** Put Back */
            put_back: number;
        };
        /** RunsPutBackRequest */
        RunsPutBackRequest: {
            /** Run Ids */
            run_ids: string[];
        };
        /**
         * RunStarter
         * @enum {string}
         */
        RunStarter: "owner" | "import" | "app";
        /**
         * RunStatus
         * @enum {string}
         */
        RunStatus: "queued" | "running" | "succeeded" | "failed" | "timed_out" | "cancelled";
        /**
         * RunSubject
         * @description The model or print it is about, with its present name.
         */
        RunSubject: {
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Is Demo */
            is_demo: boolean;
            /** Kind */
            kind: string;
            /** Name */
            name: string;
        };
        /**
         * Said
         * @description Where the form starts from.
         * @enum {string}
         */
        Said: "finished" | "failed" | "cancelled" | "ended_unseen" | "by_hand";
        /**
         * SameFile
         * @description Another model that holds identical bytes. Never merged by the app.
         */
        SameFile: {
            /** Collections */
            collections: string[];
            /**
             * Model Id
             * Format: uuid
             */
            model_id: string;
            /** Model Name */
            model_name: string;
        };
        /**
         * SamePrintKind
         * @enum {string}
         */
        SamePrintKind: "by_hand" | "possibly_the_same";
        /**
         * SamePrintQuestion
         * @description "Is it the same print?" The longest overlap is asked about first.
         */
        SamePrintQuestion: {
            kind: components["schemas"]["SamePrintKind"];
            /**
             * Other Attempt Id
             * Format: uuid
             */
            other_attempt_id: string;
            /** Other Ended By */
            other_ended_by: string | null;
            /** Other Is Counted */
            other_is_counted: boolean;
            /** Other Name */
            other_name: string | null;
            /** Other Started At */
            other_started_at: string | null;
            runs: components["schemas"]["PrintEnd"];
        };
        /** SampleOut */
        SampleOut: {
            /**
             * Attempt Id
             * Format: uuid
             */
            attempt_id: string;
            /** Findings */
            findings: {
                [key: string]: unknown;
            };
            /** Frame At */
            frame_at: string | null;
            /** Has Picture */
            has_picture: boolean;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Looks */
            looks: number;
            /**
             * Printer Id
             * Format: uuid
             */
            printer_id: string;
            /** Reason */
            reason: string | null;
            /** Sample Output */
            sample_output: boolean;
            /**
             * Sampled At
             * Format: date-time
             */
            sampled_at: string;
            /** Simulated */
            simulated: boolean;
            /** Status */
            status: string;
        };
        /**
         * SaveBlock
         * @enum {string}
         */
        SaveBlock: "demo_pictures" | "no_printer" | "no_camera" | "disk_full";
        /**
         * SavedAs
         * @enum {string}
         */
        SavedAs: "done" | "stays_in_list" | "not_counted";
        /** SavedDraftOut */
        SavedDraftOut: {
            /** Files */
            files: string[];
            /**
             * Model Id
             * Format: uuid
             */
            model_id: string;
            /** Plates */
            plates: string[];
            /** Revision Ids */
            revision_ids: string[];
        };
        /**
         * SavedFilters
         * @description A saved search. The library doesn't know spools, plates and grams.
         *
         *     It keeps ``fits_on_hand``, ``loaded_only``, ``max_grams``, ``estimates`` and the order by
         *     filament for the module that does.
         */
        "SavedFilters-Input": {
            /**
             * Collection Ids
             * @default []
             */
            collection_ids: string[];
            /**
             * Colours
             * @default []
             */
            colours: string[];
            /**
             * Creators
             * @default []
             */
            creators: string[];
            /**
             * Estimates
             * @default []
             */
            estimates: components["schemas"]["EstimateChoice"][];
            /**
             * Exact
             * @default false
             */
            exact: boolean;
            /**
             * Favourites Only
             * @default false
             */
            favourites_only: boolean;
            /**
             * Fits
             * @default []
             */
            fits: components["schemas"]["FitState"][];
            fits_on_hand?: components["schemas"]["SpoolScope"] | null;
            /**
             * Last Results
             * @default []
             */
            last_results: components["schemas"]["ResultChoice"][];
            /**
             * Licence Groups
             * @default []
             */
            licence_groups: components["schemas"]["LicenceGroup"][];
            /**
             * Loaded Only
             * @default false
             */
            loaded_only: boolean;
            /**
             * Materials
             * @default []
             */
            materials: string[];
            /** Max Grams */
            max_grams?: string | null;
            /** Max Size Mm */
            max_size_mm?: number | string | null;
            /** Min Size Mm */
            min_size_mm?: number | string | null;
            part_count?: components["schemas"]["PartCount"] | null;
            printed_within?: components["schemas"]["PrintedWithin"] | null;
            /**
             * Printers
             * @default []
             */
            printers: string[];
            /**
             * Reverse
             * @default false
             */
            reverse: boolean;
            /**
             * Sizes
             * @default []
             */
            sizes: components["schemas"]["SizeClass"][];
            sort?: components["schemas"]["SavedSort"] | null;
            /**
             * Source Kinds
             * @default []
             */
            source_kinds: components["schemas"]["SourceKind-Input"][];
            /**
             * Tag Ids
             * @default []
             */
            tag_ids: string[];
            /** Text */
            text?: string | null;
            /**
             * Without Collection
             * @default false
             */
            without_collection: boolean;
        };
        /**
         * SavedFilters
         * @description A saved search. The library doesn't know spools, plates and grams.
         *
         *     It keeps ``fits_on_hand``, ``loaded_only``, ``max_grams``, ``estimates`` and the order by
         *     filament for the module that does.
         */
        "SavedFilters-Output": {
            /**
             * Collection Ids
             * @default []
             */
            collection_ids: string[];
            /**
             * Colours
             * @default []
             */
            colours: string[];
            /**
             * Creators
             * @default []
             */
            creators: string[];
            /**
             * Estimates
             * @default []
             */
            estimates: components["schemas"]["EstimateChoice"][];
            /**
             * Exact
             * @default false
             */
            exact: boolean;
            /**
             * Favourites Only
             * @default false
             */
            favourites_only: boolean;
            /**
             * Fits
             * @default []
             */
            fits: components["schemas"]["FitState"][];
            fits_on_hand?: components["schemas"]["SpoolScope"] | null;
            /**
             * Last Results
             * @default []
             */
            last_results: components["schemas"]["ResultChoice"][];
            /**
             * Licence Groups
             * @default []
             */
            licence_groups: components["schemas"]["LicenceGroup"][];
            /**
             * Loaded Only
             * @default false
             */
            loaded_only: boolean;
            /**
             * Materials
             * @default []
             */
            materials: string[];
            /** Max Grams */
            max_grams?: string | null;
            /** Max Size Mm */
            max_size_mm?: string | null;
            /** Min Size Mm */
            min_size_mm?: string | null;
            part_count?: components["schemas"]["PartCount"] | null;
            printed_within?: components["schemas"]["PrintedWithin"] | null;
            /**
             * Printers
             * @default []
             */
            printers: string[];
            /**
             * Reverse
             * @default false
             */
            reverse: boolean;
            /**
             * Sizes
             * @default []
             */
            sizes: components["schemas"]["SizeClass"][];
            sort?: components["schemas"]["SavedSort"] | null;
            /**
             * Source Kinds
             * @default []
             */
            source_kinds: components["schemas"]["filamentry__library__contracts_browse__SourceKind"][];
            /**
             * Tag Ids
             * @default []
             */
            tag_ids: string[];
            /** Text */
            text?: string | null;
            /**
             * Without Collection
             * @default false
             */
            without_collection: boolean;
        };
        /** SavedPart */
        SavedPart: {
            /** Failed */
            failed: number | null;
            fit: components["schemas"]["FitResult"] | null;
            /** Good */
            good: number | null;
            /**
             * Revision Id
             * Format: uuid
             */
            revision_id: string;
        };
        /** SavedPrintOut */
        SavedPrintOut: {
            /** Attempt Id */
            attempt_id: string | null;
            /** Ended At */
            ended_at: string | null;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** In Trial */
            in_trial: number;
            /**
             * Last Day
             * Format: date
             */
            last_day: string;
            /** Max Bytes */
            max_bytes: number;
            /** Name */
            name: string | null;
            /** Pictures */
            pictures: number;
            /** Size Bytes */
            size_bytes: number;
            /** Started At */
            started_at: string | null;
            state: components["schemas"]["SavedPrintState"];
        };
        /** SavedPrints */
        SavedPrints: {
            blocked_by: components["schemas"]["SaveBlock"] | null;
            /** Items */
            items: components["schemas"]["SavedPrintOut"][];
        };
        /**
         * SavedPrintState
         * @enum {string}
         */
        SavedPrintState: "waiting" | "saving" | "ended" | "stopped" | "limit" | "disk_full";
        /** SavedResult */
        SavedResult: {
            /**
             * Before The End
             * @default false
             */
            before_the_end: boolean;
            /** Lines */
            lines: components["schemas"]["UsageLineView"][];
            /** Parts */
            parts: components["schemas"]["SavedPart"][];
            result: components["schemas"]["OwnerResult"] | null;
            /** Saved At */
            saved_at: string | null;
        };
        /** SavedSearchCount */
        SavedSearchCount: {
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Lost Filters */
            lost_filters: components["schemas"]["LostFilter"][];
            /** Models */
            models: number;
            /** Name */
            name: string;
            /** Version */
            version: number;
        };
        /** SavedSearchCreate */
        SavedSearchCreate: {
            filters: components["schemas"]["SavedFilters-Input"];
            /** Name */
            name: string;
        };
        /** SavedSearchOut */
        SavedSearchOut: {
            filters: components["schemas"]["SavedFilters-Output"];
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Lost Filters */
            lost_filters: components["schemas"]["LostFilter"][];
            /** Name */
            name: string;
            /** Version */
            version: number;
        };
        /** SavedSearchUpdate */
        SavedSearchUpdate: {
            filters: components["schemas"]["SavedFilters-Input"];
            /** Name */
            name: string;
            /** Version */
            version: number;
        };
        /**
         * SavedSort
         * @description The orders of the library, and the one that needs the grams of the plates.
         * @enum {string}
         */
        SavedSort: "relevance" | "recent" | "last_printed" | "added" | "name" | "least_filament";
        /**
         * SavedWithPrint
         * @description ``used_g`` null: the print was already confirmed, so the weighing was saved alone.
         */
        SavedWithPrint: {
            /**
             * Attempt Id
             * Format: uuid
             */
            attempt_id: string;
            /** Is Complete */
            is_complete: boolean;
            /** Name */
            name: string | null;
            /** Used G */
            used_g: string | null;
        };
        /** SaveModelDraftIn */
        SaveModelDraftIn: {
            /** Outcome Key */
            outcome_key: string;
            revision?: components["schemas"]["RevisionWords"] | null;
            /** Version */
            version: number;
        };
        /**
         * SaveOutcome
         * @description What happened to one save. ``result`` belongs to done, ``problem`` to refused.
         */
        SaveOutcome: {
            problem?: components["schemas"]["Problem"] | null;
            /** Result */
            result?: {
                [key: string]: unknown;
            } | null;
            state: components["schemas"]["SaveState"];
        };
        /** SavePrintRequest */
        SavePrintRequest: {
            /**
             * Last Day
             * Format: date
             */
            last_day: string;
            /**
             * Max Bytes
             * @default 100000000
             */
            max_bytes: number;
        };
        /**
         * SaveState
         * @enum {string}
         */
        SaveState: "done" | "refused" | "working" | "closed";
        /** SearchOutcome */
        SearchOutcome: {
            /** Corrections */
            corrections: components["schemas"]["Correction"][];
            layout: components["schemas"]["ResultLayout"];
            /** Matched Fields */
            matched_fields: string[];
        };
        /** SearchText */
        SearchText: {
            /** Text */
            text: string;
        };
        /** SeenRequest */
        SeenRequest: {
            /**
             * New Since
             * Format: date-time
             */
            new_since: string;
            /** Seen */
            seen: boolean;
        };
        /**
         * Sensitivity
         * @enum {string}
         */
        Sensitivity: "low" | "normal" | "high";
        /**
         * SensitivityFigures
         * @description ``trial_figures.TrialFigures`` for one sensitivity. None: nothing to measure, never 0.
         */
        SensitivityFigures: {
            /** By Kind */
            by_kind: components["schemas"]["KindFound"][];
            /** Failures */
            failures: number;
            /** Failures Found */
            failures_found: number | null;
            /** Failures Not Checked */
            failures_not_checked: number;
            /** False Alarms */
            false_alarms: number | null;
            /** False Alarms Per Hour */
            false_alarms_per_hour: number | null;
            /** Fine S */
            fine_s: number;
            /** Not Recognised */
            not_recognised: number | null;
            /** Problem Pictures */
            problem_pictures: number;
            sensitivity: components["schemas"]["Sensitivity"];
            turn_on_blocked_by: components["schemas"]["TrialBlock"] | null;
            /** Usual Delay S */
            usual_delay_s: number | null;
        };
        /** SessionState */
        SessionState: {
            /** Auth Enabled */
            auth_enabled: boolean;
            /** Csrf Token */
            csrf_token?: string | null;
            /** Expires At */
            expires_at?: string | null;
            /** Https Address */
            https_address?: string | null;
            /**
             * Insecure Cookie
             * @default false
             */
            insecure_cookie: boolean;
            /**
             * Insecure Transport
             * @default false
             */
            insecure_transport: boolean;
            /** Other Sessions */
            other_sessions?: number | null;
            /** Restored From */
            restored_from?: string | null;
            setup_code_kind?: components["schemas"]["SetupCodeKind"] | null;
            setup_reason?: components["schemas"]["SetupReason"] | null;
            /** Signed In Since */
            signed_in_since?: string | null;
            state: components["schemas"]["SessionStatus"];
        };
        /**
         * SessionStatus
         * @enum {string}
         */
        SessionStatus: "setup_required" | "signed_out" | "signed_in";
        /**
         * SettingsRequest
         * @description The whole record. The two switches of the planner's rules page may be left out.
         */
        SettingsRequest: {
            /** Avoid Leftovers */
            avoid_leftovers?: boolean | null;
            /** Avoid Night Ends */
            avoid_night_ends: boolean;
            /**
             * Extra G
             * Format: decimal
             * @example 12.5
             */
            extra_g: string;
            /**
             * Extra Percent
             * Format: decimal
             * @example 12.5
             */
            extra_percent: string;
            /** Fewer Loads */
            fewer_loads?: boolean | null;
            /** Finish Later S */
            finish_later_s: number;
            /** Prints May Run Overnight */
            prints_may_run_overnight: boolean;
            sleep_hours: components["schemas"]["HourLineBody"];
            /** Swap Time S */
            swap_time_s: number;
            /** Version */
            version: number;
            /** Weekday Hours */
            weekday_hours: components["schemas"]["HourLineBody"][] | null;
            /** Weekend Hours */
            weekend_hours: components["schemas"]["HourLineBody"][] | null;
            /** Weigh Old After Days */
            weigh_old_after_days: number;
        };
        /** SettingsSaved */
        SettingsSaved: {
            /** Avoid Leftovers */
            avoid_leftovers: boolean;
            /** Avoid Night Ends */
            avoid_night_ends: boolean;
            /** Event Id */
            event_id: string | null;
            /**
             * Extra G
             * Format: decimal
             * @example 12.5
             */
            extra_g: string;
            /**
             * Extra Percent
             * Format: decimal
             * @example 12.5
             */
            extra_percent: string;
            /** Fewer Loads */
            fewer_loads: boolean;
            /** Finish Later S */
            finish_later_s: number;
            hours_owner: components["schemas"]["HoursOwner"] | null;
            /** Plan Effect */
            plan_effect?: null;
            /** Prints May Run Overnight */
            prints_may_run_overnight: boolean;
            sleep_hours: components["schemas"]["HourLineBody"];
            /** Swap Time S */
            swap_time_s: number;
            /** Timezone */
            timezone: string;
            /**
             * Today
             * Format: date
             */
            today: string;
            /** Updated At */
            updated_at: string | null;
            updated_by: components["schemas"]["ActorType"] | null;
            /** Version */
            version: number;
            /** Weekday Hours */
            weekday_hours: components["schemas"]["HourLineBody"][] | null;
            /** Weekend Hours */
            weekend_hours: components["schemas"]["HourLineBody"][] | null;
            /** Weigh Old After Days */
            weigh_old_after_days: number;
        };
        /** SettingsView */
        SettingsView: {
            /** Avoid Leftovers */
            avoid_leftovers: boolean;
            /** Avoid Night Ends */
            avoid_night_ends: boolean;
            /**
             * Extra G
             * Format: decimal
             * @example 12.5
             */
            extra_g: string;
            /**
             * Extra Percent
             * Format: decimal
             * @example 12.5
             */
            extra_percent: string;
            /** Fewer Loads */
            fewer_loads: boolean;
            /** Finish Later S */
            finish_later_s: number;
            hours_owner: components["schemas"]["HoursOwner"] | null;
            /** Plan Effect */
            plan_effect?: null;
            /** Prints May Run Overnight */
            prints_may_run_overnight: boolean;
            sleep_hours: components["schemas"]["HourLineBody"];
            /** Swap Time S */
            swap_time_s: number;
            /** Timezone */
            timezone: string;
            /**
             * Today
             * Format: date
             */
            today: string;
            /** Updated At */
            updated_at: string | null;
            updated_by: components["schemas"]["ActorType"] | null;
            /** Version */
            version: number;
            /** Weekday Hours */
            weekday_hours: components["schemas"]["HourLineBody"][] | null;
            /** Weekend Hours */
            weekend_hours: components["schemas"]["HourLineBody"][] | null;
            /** Weigh Old After Days */
            weigh_old_after_days: number;
        };
        /** SettledUsageLineView */
        SettledUsageLineView: {
            /** After Weigh In G */
            after_weigh_in_g: string | null;
            /** Channel */
            channel: number | null;
            /** Estimate G */
            estimate_g: string | null;
            /** Estimate Was Current */
            estimate_was_current: boolean | null;
            /** Grams */
            grams: string | null;
            /** Part After Unknown */
            part_after_unknown: boolean;
            provenance: components["schemas"]["Provenance"];
            /**
             * Recorded At
             * Format: date-time
             */
            recorded_at: string;
            /** Settlement Number */
            settlement_number: number;
            /** Spool Id */
            spool_id: string | null;
            /** Superseded By */
            superseded_by: number | null;
            /** Waste Missing */
            waste_missing: boolean;
        };
        /**
         * SetupCodeKind
         * @description Where the owner finds the setup code.
         * @enum {string}
         */
        SetupCodeKind: "log" | "reset" | "fixed";
        /**
         * SetupOutcome
         * @description What happened to one try to finish setup. ``problem`` belongs to refused.
         */
        SetupOutcome: {
            problem?: components["schemas"]["Problem"] | null;
            state: components["schemas"]["SaveState"];
        };
        /**
         * SetupReason
         * @description Why a password has to be chosen.
         * @enum {string}
         */
        SetupReason: "first" | "reset";
        /** SetupRequest */
        SetupRequest: {
            /**
             * Password
             * Format: password
             */
            password: string;
            /**
             * Setup Token
             * Format: password
             */
            setup_token: string;
        };
        /**
         * Severity
         * @enum {string}
         */
        Severity: "info" | "warning" | "critical";
        /**
         * ShapeAnswer
         * @description To "Is this the shape you sliced?".
         * @enum {string}
         */
        ShapeAnswer: "yes" | "no" | "unknown";
        /** ShapeAnswerIn */
        ShapeAnswerIn: {
            answer: components["schemas"]["ShapeAnswer"];
        };
        /**
         * ShapeMatch
         * @enum {string}
         */
        ShapeMatch: "same" | "close" | "mirrored" | "different" | "not_compared";
        /**
         * ShapeRole
         * @description What one shape of the file is, for a model with several parts.
         * @enum {string}
         */
        ShapeRole: "part" | "new_part" | "leave_out";
        /**
         * ShapeRoleIn
         * @description What one shape is. ``object_keys`` are those of its row in the question.
         */
        ShapeRoleIn: {
            /** @default needed */
            kind: components["schemas"]["PartKind"];
            /** Name */
            name?: string | null;
            /** Object Keys */
            object_keys: string[];
            /** Part Id */
            part_id?: string | null;
            /** Quantity */
            quantity?: number | null;
            role: components["schemas"]["ShapeRole"];
        };
        /**
         * ShapeRowOut
         * @description One shape of the file, with the part it probably is.
         */
        ShapeRowOut: {
            answer?: components["schemas"]["ShapeRoleIn"] | null;
            change: components["schemas"]["PartChange"];
            confidence: components["schemas"]["Confidence"];
            /** Existing Part Id */
            existing_part_id: string | null;
            /**
             * Is Same Shape
             * @default false
             */
            is_same_shape: boolean;
            kind: components["schemas"]["PartKind"];
            /** Name */
            name: string;
            /** Object Keys */
            object_keys: string[];
            /** Object Names */
            object_names: string[];
            /** Quantity */
            quantity: number;
            /** Reasons */
            reasons: components["schemas"]["ReasonOut"][];
            /** Revision Label */
            revision_label?: string | null;
        };
        /**
         * ShownAlert
         * @description An alert as the page showed it. With more periods by now it stays as it is.
         */
        ShownAlert: {
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Periods */
            periods: number;
        };
        /**
         * ShownStatus
         * @description "Behaviour: status of an import".
         * @enum {string}
         */
        ShownStatus: "waiting" | "checking" | "ready" | "question" | "not_read" | "added" | "turned_down" | "discarded";
        /**
         * SignalState
         * @description Why a live value is, or is not, shown. Only ``fresh`` may look live.
         * @enum {string}
         */
        SignalState: "fresh" | "stale" | "unknown" | "unavailable" | "unsupported" | "permission_denied";
        /** SignInRequest */
        SignInRequest: {
            /**
             * Password
             * Format: password
             */
            password: string;
        };
        /**
         * SimilarEmptyWeight
         * @description The empty weight of the last added spool of the same kind, to start from. It is a guess.
         */
        SimilarEmptyWeight: {
            /** Label */
            label: string;
            /**
             * Tare G
             * Format: decimal
             * @example 12.5
             */
            tare_g: string;
        };
        /**
         * Size
         * @description Millimetres.
         */
        Size: {
            /** X */
            x: string;
            /** Y */
            y: string;
            /** Z */
            z: string;
        };
        /**
         * SizeClass
         * @description The longest side of the largest part.
         * @enum {string}
         */
        SizeClass: "s" | "m" | "l" | "unknown";
        /**
         * SizeMm
         * @description The outside size in millimetres.
         */
        SizeMm: {
            /** X */
            x: string;
            /** Y */
            y: string;
            /** Z */
            z: string;
        };
        /**
         * SizeOrigin
         * @enum {string}
         */
        SizeOrigin: "file" | "assumed_mm" | "set_by_you" | "measured";
        /**
         * SizeOut
         * @description Every size is in millimetres. ``value`` is what Size, search and Compare use.
         */
        SizeOut: {
            /** File Has Unit */
            file_has_unit: boolean;
            file_numbers: components["schemas"]["Size"] | null;
            in_file: components["schemas"]["Size"] | null;
            in_file_origin: components["schemas"]["SizeOrigin"] | null;
            measured: components["schemas"]["MeasuredSides-Output"] | null;
            /** Mm Per Unit */
            mm_per_unit: string | null;
            origin: components["schemas"]["SizeOrigin"] | null;
            /** Per Plate */
            per_plate: components["schemas"]["Size"][];
            /** Set At */
            set_at: string | null;
            value: components["schemas"]["Size"] | null;
        };
        /**
         * SizeUnit
         * @description What the numbers of a file without a unit mean, in the words of the owner.
         * @enum {string}
         */
        SizeUnit: "mm" | "cm" | "inch" | "m" | "unknown";
        /** SkippedAttempt */
        SkippedAttempt: {
            /**
             * Attempt Id
             * Format: uuid
             */
            attempt_id: string;
            /** Reason */
            reason: string;
        };
        /** SkippedPictures */
        SkippedPictures: {
            /** Count */
            count: number;
            reason: components["schemas"]["SkipReason"];
        };
        /**
         * SkipReason
         * @enum {string}
         */
        SkipReason: "demo_picture" | "not_a_picture" | "too_large" | "too_many" | "same_second" | "no_longer_kept";
        /** SlicedFileRowOut */
        SlicedFileRowOut: {
            answer: components["schemas"]["FileForPlateIn"] | null;
            /** Best Guess */
            best_guess: string | null;
            /** File Name */
            file_name: string;
            /**
             * Import Id
             * Format: uuid
             */
            import_id: string;
            /** Reasons */
            reasons: string[];
            /** Sliced Plate */
            sliced_plate: string | null;
        };
        /** SliceFirstOut */
        SliceFirstOut: {
            /** Gone File Id */
            gone_file_id: string | null;
            /** Model File Id */
            model_file_id: string | null;
            /**
             * Why
             * @enum {string}
             */
            why: "project" | "newest_project" | "stl" | "none";
        };
        /**
         * SlotAssignmentView
         * @description ``spool_id`` null: the slot is empty. A slot that is not listed is unknown.
         */
        SlotAssignmentView: {
            /** Channel */
            channel: number | null;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /**
             * Loaded From
             * Format: date-time
             */
            loaded_from: string;
            /** Loaded Until */
            loaded_until: string | null;
            /**
             * Printer Id
             * Format: uuid
             */
            printer_id: string;
            /** Since Unknown */
            since_unknown: boolean;
            slot_kind: components["schemas"]["SlotKind"];
            /** Spool Id */
            spool_id: string | null;
        };
        /**
         * SlotAtStart
         * @description A slot when the print started, as the owner had set it.
         */
        SlotAtStart: {
            /** Channel */
            channel: number;
            content: components["schemas"]["SlotContent"];
            /** Net G */
            net_g?: string | null;
            /** Set At */
            set_at?: string | null;
            spool?: components["schemas"]["filamentry__printer__result_contracts__SpoolRef"] | null;
        };
        /**
         * SlotChanged
         * @description ``event_id`` null: nothing changed. ``confirmed_prints``: ask what to do with their grams.
         *
         *     The grams can move to ``grams_can_move_to``: the new spool, or the one that was in the slot
         *     before when the present one went in later than was said. ``reopened_prints`` are confirmed and
         *     got a second spool, or an unknown one, so they wait for its grams.
         */
        SlotChanged: {
            /** Changed */
            changed: boolean;
            /** Confirmed Prints */
            confirmed_prints: components["schemas"]["ConfirmedPrint"][];
            /** Event Id */
            event_id: string | null;
            grams_can_move_to: components["schemas"]["SpoolRefOut"] | null;
            left: components["schemas"]["SlotRefOut"] | null;
            /** Reopened Prints */
            reopened_prints: string[];
            /** Since */
            since: string | null;
            slot: components["schemas"]["SlotRefOut"];
        };
        /**
         * SlotChangeRequest
         * @description What the owner says is in a slot, and since when.
         *
         *     ``since`` null is "Just now", ``since_unknown`` "I don't know". ``move`` takes the spool out of
         *     the slot it is in now; without it that is refused (409 ``spool_in_other_slot``).
         */
        SlotChangeRequest: {
            /** Channel */
            channel?: number | null;
            content: components["schemas"]["SlotContent"];
            /**
             * Move
             * @default false
             */
            move: boolean;
            /**
             * Printer Id
             * Format: uuid
             */
            printer_id: string;
            /** Since */
            since?: string | null;
            /**
             * Since Unknown
             * @default false
             */
            since_unknown: boolean;
            slot_kind: components["schemas"]["SlotKind"];
            /** Spool Id */
            spool_id?: string | null;
        };
        /**
         * SlotColourKept
         * @description ``event_id`` null: that was said already, so there is nothing to undo.
         */
        SlotColourKept: {
            /** Active Channel */
            active_channel: number | null;
            /** Active Is Fresh */
            active_is_fresh: boolean;
            /** Active Seen At */
            active_seen_at: string | null;
            /** Event Id */
            event_id: string | null;
            /** Has Unreported Slots */
            has_unreported_slots: boolean;
            holder: components["schemas"]["filamentry__filament__schemas_slots__SlotOut"];
            /**
             * Now
             * Format: date-time
             */
            now: string;
            /**
             * Printer Id
             * Format: uuid
             */
            printer_id: string;
            /** Slots */
            slots: components["schemas"]["filamentry__filament__schemas_slots__SlotOut"][];
            source: components["schemas"]["filamentry__printer__contracts__SourceKind"];
        };
        /**
         * SlotContent
         * @description What the owner said about a place. Unknown is never treated as empty.
         * @enum {string}
         */
        SlotContent: "spool" | "empty" | "unknown";
        /**
         * SlotKind
         * @description An external spool holder and an unknown slot are different facts.
         * @enum {string}
         */
        SlotKind: "feeder" | "external" | "unknown";
        /**
         * SlotPreview
         * @description ``leaves``: where the chosen spool is now. ``spools``: those of which the figures change.
         *
         *     ``confirmed_prints_that_stay``: the change says that their spool wasn't in the slot, but there
         *     is no other spool to move their grams to, so nothing is asked after saving.
         */
        SlotPreview: {
            /** Confirmed Prints That Stay */
            confirmed_prints_that_stay: components["schemas"]["ConfirmedPrint"][];
            leaves: components["schemas"]["SlotRefOut"] | null;
            /** Prints */
            prints: components["schemas"]["ChangedPrint"][];
            /** Spools */
            spools: components["schemas"]["SpoolAfter"][];
        };
        /** SlotRef */
        SlotRef: {
            /** Channel */
            channel: number | null;
            slot_kind: components["schemas"]["SlotKind"];
        };
        /** SlotRefOut */
        SlotRefOut: {
            /** Channel */
            channel: number | null;
            slot_kind: components["schemas"]["SlotKind"];
        };
        /**
         * SlotStay
         * @description A time that the spool was in a slot. ``loaded_until`` null: it is there now.
         */
        SlotStay: {
            /** Channel */
            channel: number | null;
            /**
             * Loaded From
             * Format: date-time
             */
            loaded_from: string;
            /** Loaded Until */
            loaded_until: string | null;
            /** Since Unknown */
            since_unknown: boolean;
            slot_kind: components["schemas"]["SlotKind"];
        };
        /** SlotsView */
        SlotsView: {
            /**
             * At
             * Format: date-time
             */
            at: string;
            /**
             * Printer Id
             * Format: uuid
             */
            printer_id: string;
            /** Slots */
            slots: components["schemas"]["SlotAssignmentView"][];
        };
        /**
         * SourceFilter
         * @enum {string}
         */
        SourceFilter: "computer" | "phone" | "folder";
        /**
         * SourceKind
         * @enum {string}
         */
        "SourceKind-Input": "own_design" | "web_link" | "file_only" | "unknown";
        /** SourceOut */
        SourceOut: {
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Label */
            label: string | null;
            /** Not Working Since */
            not_working_since: string | null;
            /** Url */
            url: string;
            /** Version Text */
            version_text: string | null;
        };
        /** SourceSaved */
        SourceSaved: {
            /**
             * Already Saved
             * @default false
             */
            already_saved: boolean;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /**
             * Same Link
             * @default []
             */
            same_link: components["schemas"]["LinkMatch"][];
        };
        /** SourceWrite */
        SourceWrite: {
            /** Label */
            label?: string | null;
            /** Url */
            url: string;
            /** Version Text */
            version_text?: string | null;
        };
        /** SpoolAfter */
        SpoolAfter: {
            after: components["schemas"]["AmountOut"];
            before: components["schemas"]["AmountOut"];
            spool: components["schemas"]["SpoolRefOut"];
        };
        /**
         * SpoolAmount
         * @description A row of the planner's numbers under "Why doesn't it fit".
         */
        SpoolAmount: {
            /** Is At Least */
            is_at_least: boolean;
            needed: components["schemas"]["AnswerValue"] | null;
            on_spool: components["schemas"]["AnswerValue"] | null;
            /** Plates */
            plates: components["schemas"]["AnswerLink"][];
            reserved: components["schemas"]["AnswerValue"] | null;
            short: components["schemas"]["AnswerValue"] | null;
            spool: components["schemas"]["AnswerLink"];
        };
        /**
         * SpoolEffect
         * @description One spool before and after the save. None: unknown.
         */
        SpoolEffect: {
            /** After G */
            after_g: string | null;
            /** After Is At Most */
            after_is_at_most: boolean;
            /** Before G */
            before_g: string | null;
            /** Is Held */
            is_held: boolean;
            /** New Plates G */
            new_plates_g: string | null;
            /** Over By G */
            over_by_g: string | null;
            /**
             * Released G
             * Format: decimal
             * @example 12.5
             */
            released_g: string;
            spool: components["schemas"]["filamentry__printer__result_contracts__SpoolRef"];
        };
        /** SpoolGrams */
        SpoolGrams: {
            /**
             * Grams
             * Format: decimal
             * @example 12.5
             */
            grams: string;
            spool: components["schemas"]["filamentry__printer__result_contracts__SpoolRef"];
        };
        /**
         * SpoolLeft
         * @description The spool with the least left after every plate, with the spare taken off.
         */
        SpoolLeft: {
            /**
             * Free G
             * Format: decimal
             * @example 12.5
             */
            free_g: string;
            /**
             * Left G
             * Format: decimal
             * @example 12.5
             */
            left_g: string;
            /**
             * Needed G
             * Format: decimal
             * @example 12.5
             */
            needed_g: string;
            spool: components["schemas"]["filamentry__planner__contracts__SpoolRef"];
        };
        /**
         * SpoolPage
         * @description What the page of a spool shows beside its description, which ``GET /spools/{id}`` has.
         *
         *     ``slots``: newest first, of the printer that is followed.
         */
        SpoolPage: {
            amount: components["schemas"]["AmountOut"];
            /** Can Be Deleted */
            can_be_deleted: boolean;
            cannot_be_used_up: components["schemas"]["ObstacleOut"] | null;
            /** Holds */
            holds: components["schemas"]["HoldOut"][];
            last_print: components["schemas"]["LastPrintOut"] | null;
            last_weighing: components["schemas"]["LastWeighing"] | null;
            /** Needs Weighing */
            needs_weighing: boolean;
            /** Prints In The Way */
            prints_in_the_way: components["schemas"]["PrintInTheWay"][];
            /** Retired At */
            retired_at: string | null;
            slot: components["schemas"]["SlotRefOut"] | null;
            /** Slots */
            slots: components["schemas"]["SlotStay"][];
            spool: components["schemas"]["SpoolRefOut"];
            why_not_free: components["schemas"]["WhyNotFree"] | null;
        };
        /**
         * SpoolRefOut
         * @description A spool as it is told apart everywhere: by its name and its short code.
         */
        SpoolRefOut: {
            /** Code */
            code: string | null;
            /** Colour Hex */
            colour_hex: string | null;
            /** Colour Name */
            colour_name: string | null;
            /** Derived Colour Name */
            derived_colour_name: string | null;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Is Demo */
            is_demo: boolean;
            /** Label */
            label: string;
            /** Material */
            material: string;
        };
        /** SpoolReservationView */
        SpoolReservationView: {
            /** Already Weighed */
            already_weighed: boolean;
            /** Channel */
            channel: number | null;
            /**
             * Estimate G
             * Format: decimal
             * @example 12.5
             */
            estimate_g: string;
            /** Label */
            label: string;
            /**
             * Planned Run Id
             * Format: uuid
             */
            planned_run_id: string;
            /**
             * Reserved G
             * Format: decimal
             * @example 12.5
             */
            reserved_g: string;
            state: components["schemas"]["ReservationState"];
        };
        /**
         * SpoolRow
         * @description ``is_before_running_print``: a running print uses it, and it was last weighed before that.
         */
        SpoolRow: {
            amount: components["schemas"]["AmountOut"];
            /** Brand */
            brand: string | null;
            cannot_be_used_up: components["schemas"]["ObstacleOut"] | null;
            /** Is Before Running Print */
            is_before_running_print: boolean;
            last_weighing: components["schemas"]["LastWeighing"] | null;
            /** Needs Weighing */
            needs_weighing: boolean;
            /** Reserved Plates */
            reserved_plates: number;
            slot: components["schemas"]["SlotRefOut"] | null;
            spool: components["schemas"]["SpoolRefOut"];
            why_not_free: components["schemas"]["WhyNotFree"] | null;
        };
        /**
         * SpoolScope
         * @description Which filament "Fits filament on hand" may count on.
         * @enum {string}
         */
        SpoolScope: "free" | "all";
        /**
         * SpoolSettingsRequest
         * @description ``low_stock_g`` null turns the low-stock check off. After how many days a weight is old is
         *     saved with the settings of the planner.
         */
        SpoolSettingsRequest: {
            /** Low Stock G */
            low_stock_g: string | null;
            /** Version */
            version: number;
        };
        /** SpoolSettingsView */
        SpoolSettingsView: {
            /** Low Stock G */
            low_stock_g: string | null;
            /** Version */
            version: number;
            /** Weight Old After Days */
            weight_old_after_days: number;
        };
        /**
         * SpoolSort
         * @enum {string}
         */
        SpoolSort: "plan" | "name" | "free" | "least" | "weighed" | "added";
        /** SpoolsRequest */
        SpoolsRequest: {
            /** Spool Ids */
            spool_ids: string[];
        };
        /** SpoolSuggestion */
        SpoolSuggestion: {
            /** Colour Hex */
            colour_hex: string | null;
            /** Colour Name */
            colour_name: string | null;
            /** Is Demo */
            is_demo: boolean;
            /** Is Used Up */
            is_used_up: boolean;
            /** Material */
            material: string;
            /** Net G */
            net_g: string | null;
            spool: components["schemas"]["filamentry__planner__contracts__SpoolRef"];
        };
        /**
         * SpoolToWeigh
         * @description Null: nothing to suggest, so the owner picks one.
         */
        SpoolToWeigh: {
            spool: components["schemas"]["SpoolRefOut"] | null;
        };
        /**
         * SpoolView
         * @description One spool. ``available_g`` is what a plan may use; ``net_g`` can be slightly negative.
         */
        SpoolView: {
            amount_state: components["schemas"]["AmountState"];
            /** Available G */
            available_g: string | null;
            /** Bought Net G */
            bought_net_g: string | null;
            /** Brand */
            brand: string | null;
            /** Code */
            code: string;
            /** Colour Hex */
            colour_hex: string | null;
            /** Colour Name */
            colour_name: string | null;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /**
             * Estimated Since G
             * Format: decimal
             * @example 12.5
             */
            estimated_since_g: string;
            /** Expected Leftover G */
            expected_leftover_g: string | null;
            /** Family */
            family: string | null;
            /** Finish */
            finish: string | null;
            /** Gross G */
            gross_g: string | null;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Is Upper Bound */
            is_upper_bound: boolean;
            /** Label */
            label: string;
            /** Label Printed At */
            label_printed_at: string | null;
            /** Lot */
            lot: string | null;
            /** Material */
            material: string;
            /** Measured At */
            measured_at: string | null;
            /** Net G */
            net_g: string | null;
            /** Notes */
            notes: string | null;
            /** Over Reserved G */
            over_reserved_g: string | null;
            /** Price */
            price: string | null;
            /** Prints Miss Waste */
            prints_miss_waste: boolean;
            /**
             * Reserved G
             * Format: decimal
             * @example 12.5
             */
            reserved_g: string;
            /** Retired At */
            retired_at: string | null;
            /** Saved Tare G */
            saved_tare_g: string | null;
            /** Simulated */
            simulated: boolean;
            /** Stock Revision */
            stock_revision: number;
            /** Tare Copied From */
            tare_copied_from: string | null;
            /** Tare G */
            tare_g: string | null;
            /** Tare Is Guess */
            tare_is_guess: boolean;
            /** Version */
            version: number;
            /**
             * Weighed Holds G
             * Format: decimal
             * @example 12.5
             */
            weighed_holds_g: string;
        };
        /**
         * StartKnown
         * @description How the start of an observed print is known.
         * @enum {string}
         */
        StartKnown: "seen" | "range" | "first_report" | "already_printing";
        /** StatusCounts */
        StatusCounts: {
            /** Added */
            added: number;
            /** All */
            all: number;
            /** Checking */
            checking: number;
            /** Needs You */
            needs_you: number;
            /** Turned Down */
            turned_down: number;
        };
        /**
         * StatusFilter
         * @enum {string}
         */
        StatusFilter: "checking" | "needs_you" | "added" | "turned_down";
        /** StatusOut */
        StatusOut: {
            /** Capabilities */
            capabilities: {
                [key: string]: unknown;
            } | null;
            /** Checked At */
            checked_at: string | null;
            /** Detail */
            detail: string | null;
            last_error: components["schemas"]["RunOut"] | null;
            last_run: components["schemas"]["RunOut"] | null;
            /** Name */
            name: string;
            provider_kind: components["schemas"]["ProviderKind"];
            /** Queued */
            queued: {
                [key: string]: number;
            };
            /** Sample */
            sample: boolean;
            state: components["schemas"]["AiState"];
            /** Text Model */
            text_model: string | null;
            /** Vision Model */
            vision_model: string | null;
        };
        /**
         * StepOutcome
         * @enum {string}
         */
        StepOutcome: "passed" | "failed" | "not_set_up" | "not_run";
        /** StepResult */
        StepResult: {
            outcome: components["schemas"]["StepOutcome"];
            /** Reason */
            reason: string | null;
            step: components["schemas"]["ConnectionStep"];
            /** Took S */
            took_s: number | null;
        };
        /** StorageOut */
        StorageOut: {
            backups: components["schemas"]["BackupsOut"];
            /** Counted At */
            counted_at: string | null;
            disk: components["schemas"]["DiskStateOut"];
            /** Rows */
            rows: components["schemas"]["UsageRow"][];
        };
        /**
         * StoredKind
         * @description The rows of "What is where" (docs/design/D9.md).
         * @enum {string}
         */
        StoredKind: "originals" | "database" | "previews" | "pictures" | "cache";
        /**
         * StreamDetails
         * @description The status or the camera, each on its own.
         */
        StreamDetails: {
            /** Last Answer At */
            last_answer_at: string | null;
            /** Last Received At */
            last_received_at: string | null;
            /** Lost Today */
            lost_today: number;
            /** Next Try At */
            next_try_at: string | null;
            problem: components["schemas"]["ConnectionProblem"] | null;
            /** Tries Since */
            tries_since: number;
            /** Unreadable */
            unreadable: number;
            /** Unwatched Every S */
            unwatched_every_s?: number | null;
            /** Usual Every S */
            usual_every_s: number;
        };
        /**
         * StretchKind
         * @enum {string}
         */
        StretchKind: "status_gap" | "camera_gap" | "paused" | "not_watched" | "reading_change" | "error_code";
        /**
         * StretchView
         * @description A ``StretchOfPrint``.
         */
        StretchView: {
            /**
             * Began At
             * Format: date-time
             */
            began_at: string;
            /** Ended At */
            ended_at: string | null;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            kind: components["schemas"]["StretchKind"];
            /** Values */
            values: {
                [key: string]: string | null;
            };
        };
        /**
         * SubfolderAnswer
         * @enum {string}
         */
        SubfolderAnswer: "use_folder" | "empty" | "gone";
        /** SubfolderAnswerIn */
        SubfolderAnswerIn: {
            answer: components["schemas"]["SubfolderAnswer"];
            /**
             * Question Id
             * Format: uuid
             */
            question_id: string;
        };
        /**
         * SubfolderState
         * @enum {string}
         */
        SubfolderState: "available" | "empty" | "unreachable" | "other_disk" | "gone" | "checking";
        /**
         * SubjectKind
         * @enum {string}
         */
        SubjectKind: "model" | "plan" | "print";
        /** SuggestedDescription */
        SuggestedDescription: {
            changed_since: components["schemas"]["ChangedSince"] | null;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /**
             * Made At
             * Format: date-time
             */
            made_at: string;
            /** Model Version */
            model_version: string | null;
            /** Parts */
            parts: (components["schemas"]["AnswerText"] | components["schemas"]["AnswerValue"] | components["schemas"]["AnswerLink"])[];
            /** Sample */
            sample: boolean;
            status: components["schemas"]["ProposalStatus"];
        };
        /** SuggestedLineView */
        SuggestedLineView: {
            /** Channel */
            channel: number | null;
            /** Estimate G */
            estimate_g: string | null;
            /** Estimate Stale */
            estimate_stale: boolean;
            provenance: components["schemas"]["Provenance"] | null;
            /** Spool Id */
            spool_id: string | null;
            /** Suggested G */
            suggested_g: string | null;
        };
        /**
         * SuggestedTagMatch
         * @description A suggested tag that says one of the words. It isn't a match until it is accepted.
         */
        SuggestedTagMatch: {
            /** Is Demo */
            is_demo: boolean;
            /** Is Sample */
            is_sample: boolean;
            /**
             * Model Id
             * Format: uuid
             */
            model_id: string;
            /** Model Name */
            model_name: string;
            origin: components["schemas"]["SuggestionOrigin"];
            /**
             * Proposal Id
             * Format: uuid
             */
            proposal_id: string;
            /** Tag */
            tag: string;
        };
        /** SuggestedTagPart */
        SuggestedTagPart: {
            /** Text */
            text: string;
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            type: "suggested_tag";
        };
        /** SuggestedTags */
        SuggestedTags: {
            counts: components["schemas"]["SuggestionCounts"];
            /** Items */
            items: components["schemas"]["ModelSuggestions"][];
            /** Limit */
            limit: number;
            /** Never Looked At */
            never_looked_at: number;
            /** Offset */
            offset: number;
            run: components["schemas"]["RunRow"] | null;
            /** Total */
            total: number;
        };
        /** SuggestionCounts */
        SuggestionCounts: {
            /** Added */
            added: number;
            /** Ai */
            ai: number;
            /** Rejected */
            rejected: number;
            /** Review */
            review: number;
            /** Rules */
            rules: number;
        };
        /**
         * SuggestionDecision
         * @enum {string}
         */
        SuggestionDecision: "accept" | "reject" | "change" | "drop" | "undo";
        /**
         * SuggestionMaker
         * @enum {string}
         */
        SuggestionMaker: "rule" | "ai";
        /**
         * SuggestionOrigin
         * @enum {string}
         */
        SuggestionOrigin: "ai" | "sample_ai" | "rule";
        /**
         * Suggestions
         * @description At most 4 models, 3 tags and 3 collections, each the best first.
         */
        Suggestions: {
            /** Collections */
            collections: components["schemas"]["NameSuggestion"][];
            /** Models */
            models: components["schemas"]["ModelSuggestion"][];
            /** Tags */
            tags: components["schemas"]["NameSuggestion"][];
        };
        /** SuggestionsOfModel */
        SuggestionsOfModel: {
            description: components["schemas"]["SuggestedDescription"] | null;
            description_run: components["schemas"]["RunRow"] | null;
            /** Tags */
            tags: components["schemas"]["TagSuggestionOut"][];
        };
        /**
         * SuggestionState
         * @enum {string}
         */
        SuggestionState: "open" | "accepted" | "changed" | "rejected" | "replaced" | "dropped";
        /**
         * SuggestionView
         * @enum {string}
         */
        SuggestionView: "review" | "ai" | "rules" | "rejected" | "added";
        /** SuggestRequest */
        SuggestRequest: {
            /**
             * Features
             * @default [
             *       "tags"
             *     ]
             */
            features: components["schemas"]["Feature"][];
            /** Model Ids */
            model_ids: string[];
        };
        /**
         * SummaryOut
         * @description The accepted summary. None values: there is none yet.
         */
        SummaryOut: {
            /** Edited */
            edited: boolean;
            /**
             * Model Id
             * Format: uuid
             */
            model_id: string;
            /** Model Version */
            model_version: string | null;
            /** Proposal Id */
            proposal_id: string | null;
            /** Sample */
            sample: boolean;
            /** Text */
            text: string | null;
        };
        /** SystemInfo */
        SystemInfo: {
            /** Demo */
            demo: boolean;
            /** Timezone */
            timezone: string;
        };
        /**
         * TagAddedBy
         * @enum {string}
         */
        TagAddedBy: "you" | "ai_accepted" | "ai_automatic" | "you_and_ai";
        /**
         * TagAppliedBy
         * @description Who let a proposal become a tag.
         * @enum {string}
         */
        TagAppliedBy: "owner" | "automatic";
        /** TagCreate */
        TagCreate: {
            /** Name */
            name: string;
        };
        /** TagDecision */
        TagDecision: {
            /** Accept */
            accept: boolean;
        };
        /** TagDecisionRequest */
        TagDecisionRequest: {
            decision: components["schemas"]["SuggestionDecision"];
            /**
             * Suggestion Id
             * Format: uuid
             */
            suggestion_id: string;
            /** Tag */
            tag?: string | null;
        };
        /**
         * TagDecisionResult
         * @description Each is saved by itself. ``error_code`` None: it was saved.
         */
        TagDecisionResult: {
            /** Error Code */
            error_code: string | null;
            /** Message */
            message: string | null;
            suggestion: components["schemas"]["TagSuggestionOut"] | null;
            /**
             * Suggestion Id
             * Format: uuid
             */
            suggestion_id: string;
        };
        /** TagDecisionResults */
        TagDecisionResults: {
            /** Results */
            results: components["schemas"]["TagDecisionResult"][];
        };
        /** TagDecisionsRequest */
        TagDecisionsRequest: {
            /** Decisions */
            decisions: components["schemas"]["TagDecisionRequest"][];
        };
        /** TagInfo */
        TagInfo: {
            added_by: components["schemas"]["TagAddedBy"];
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Is Sample */
            is_sample: boolean;
            /** Models */
            models: number;
            /** Name */
            name: string;
            /** Version */
            version: number;
        };
        /** TagLock */
        TagLock: {
            /** Locked */
            locked: boolean;
            /** Tag */
            tag: string;
        };
        /** TagName */
        TagName: {
            /** Tag */
            tag: string;
        };
        /** TagOut */
        TagOut: {
            applied_by: components["schemas"]["TagAppliedBy"] | null;
            /** Origin */
            origin: string | null;
            /** Proposal Id */
            proposal_id: string | null;
            state: components["schemas"]["TagState"];
            /** Tag */
            tag: string;
        };
        /** TagOverview */
        TagOverview: {
            /** Suggestions Waiting */
            suggestions_waiting: number;
            /** Tags */
            tags: components["schemas"]["TagInfo"][];
        };
        /** TagRename */
        TagRename: {
            /** Name */
            name: string;
            /** Version */
            version: number;
        };
        /** TagRunPreview */
        TagRunPreview: {
            /** Expected S */
            expected_s: number | null;
            /** Models */
            models: number;
        };
        /**
         * TagRunRequest
         * @description ``model_ids`` None: the models never looked at, the newest first.
         */
        TagRunRequest: {
            /** Model Ids */
            model_ids: string[] | null;
            /** With Ai */
            with_ai: boolean;
            /** With Rules */
            with_rules: boolean;
        };
        /** TagRunStarted */
        TagRunStarted: {
            /** From Rules */
            from_rules: number;
            run: components["schemas"]["RunRow"] | null;
        };
        /**
         * TagState
         * @enum {string}
         */
        TagState: "manual" | "suggested" | "accepted" | "rejected" | "locked";
        /** TagSuggestionOut */
        TagSuggestionOut: {
            changed_since: components["schemas"]["ChangedSince"] | null;
            /** Changed To */
            changed_to: string | null;
            /** Decided At */
            decided_at: string | null;
            /** Existing Tag */
            existing_tag: string | null;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Is Automatic */
            is_automatic: boolean;
            /**
             * Made At
             * Format: date-time
             */
            made_at: string;
            maker: components["schemas"]["SuggestionMaker"];
            /** Reason */
            reason: (components["schemas"]["AnswerText"] | components["schemas"]["AnswerValue"] | components["schemas"]["AnswerLink"])[];
            /** Sample */
            sample: boolean;
            state: components["schemas"]["SuggestionState"];
            /** Tag */
            tag: string;
        };
        /** TareCorrectionView */
        TareCorrectionView: {
            after: components["schemas"]["AmountOut"];
            /** Event Id */
            event_id: string | null;
            /** Net G */
            net_g: string | null;
            /** Previous Net G */
            previous_net_g: string | null;
            /** Previous Tare G */
            previous_tare_g: string | null;
            /** Readings */
            readings: components["schemas"]["RestatedReadingView"][];
            /**
             * Spool Id
             * Format: uuid
             */
            spool_id: string;
            /**
             * Tare G
             * Format: decimal
             * @example 12.5
             */
            tare_g: string;
        };
        /** TareRequest */
        TareRequest: {
            /** Reason */
            reason?: string | null;
            /**
             * Tare G
             * Format: decimal
             * @example 12.5
             */
            tare_g: string;
        };
        /** TextPart */
        TextPart: {
            /** Text */
            text: string;
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            type: "text";
        };
        /**
         * TextRange
         * @description Characters of a text: ``text[start:end]``.
         */
        TextRange: {
            /** End */
            end: number;
            /** Start */
            start: number;
        };
        /**
         * TimesRequest
         * @description The times of a print logged by hand, both as they are now in the form. None: unknown.
         */
        TimesRequest: {
            /** Ended At */
            ended_at: string | null;
            /** Started At */
            started_at: string | null;
        };
        /**
         * TotalsOut
         * @description Figures that don't count are unknown. Null: nothing is known.
         */
        TotalsOut: {
            /** Complete */
            complete: boolean;
            /** Known Duration S */
            known_duration_s: number | null;
            /** Known Grams */
            known_grams: string | null;
            /** Plates Without Duration */
            plates_without_duration: number;
            /** Plates Without Grams */
            plates_without_grams: number;
        };
        /**
         * TreeEntryOut
         * @description A subfolder in the picker.
         */
        TreeEntryOut: {
            /** Has Subfolders */
            has_subfolders: boolean;
            /** Is Watched */
            is_watched: boolean;
            /** Name */
            name: string;
            /** Path */
            path: string;
            /** Readable Files */
            readable_files: number;
        };
        /**
         * TrialBlock
         * @description Why a button of the trial is off. Codes of a refusal too.
         * @enum {string}
         */
        TrialBlock: "ai_off" | "not_set_up" | "no_answer" | "no_picture_model" | "sample_ai" | "too_few_labels" | "too_few_failures" | "trial_runs" | "example_only" | "in_use";
        /**
         * TrialCounts
         * @description Every group apart; none is ever added to the good ones.
         */
        TrialCounts: {
            /** Added Since Result */
            added_since_result: number;
            /** Failures */
            failures: number;
            /** Labelled */
            labelled: number;
            /** Left Out */
            left_out: number;
            /** Not Labelled */
            not_labelled: number;
            /** Pictures */
            pictures: number;
            /** Single Problem Pictures */
            single_problem_pictures: number;
            /** Skipped */
            skipped: number;
            /** Without Time */
            without_time: number;
        };
        /** TrialCreate */
        TrialCreate: {
            /**
             * Interval S
             * @default 30
             */
            interval_s: number;
            /** Name */
            name: string;
            /**
             * Persistence S
             * @default 30
             */
            persistence_s: number;
            /** @default normal */
            sensitivity: components["schemas"]["Sensitivity"];
        };
        /**
         * TrialKind
         * @enum {string}
         */
        TrialKind: "own" | "sample";
        /**
         * TrialLabel
         * @enum {string}
         */
        TrialLabel: "loose_strands" | "lifted_corner" | "part_moved" | "nothing_wrong";
        /** TrialMistake */
        TrialMistake: {
            /** Explanation */
            explanation: string | null;
            kind: components["schemas"]["DetectionKind"];
            /** Labels */
            labels: components["schemas"]["TrialLabel"][];
            /** Not Checked */
            not_checked: number;
            not_checked_reason: components["schemas"]["MissReason"] | null;
            /** Pictures */
            pictures: components["schemas"]["TrialPictureOut"][];
            said: components["schemas"]["DetectionSaid"] | null;
            /** Said In */
            said_in: number | null;
            said_kind: components["schemas"]["DetectionKind"] | null;
            sort: components["schemas"]["MistakeSort"];
        };
        /** TrialMistakes */
        TrialMistakes: {
            /** False Alarms */
            false_alarms: number;
            /** Items */
            items: components["schemas"]["TrialMistake"][];
            /** Limit */
            limit: number;
            /** Missed */
            missed: number;
            /** Offset */
            offset: number;
            sensitivity: components["schemas"]["Sensitivity"];
            /** Total */
            total: number;
        };
        /**
         * TrialNote
         * @description What the page quotes of the trial with a result.
         */
        TrialNote: {
            /** Failures */
            failures: number;
            /** Failures Found */
            failures_found: number | null;
            /** False Alarms */
            false_alarms: number | null;
            /** Fine S */
            fine_s: number;
            /** Is Example */
            is_example: boolean;
            kind: components["schemas"]["TrialKind"];
            sensitivity: components["schemas"]["Sensitivity"];
        };
        /** TrialOut */
        TrialOut: {
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /**
             * Frame Count
             * @default 0
             */
            frame_count: number;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Interval S */
            interval_s: number;
            /** Model Version */
            model_version: string | null;
            /** Name */
            name: string;
            /** Persistence S */
            persistence_s: number;
            provider_kind: components["schemas"]["ProviderKind"] | null;
            /** Result */
            result: {
                [key: string]: unknown;
            } | null;
            sensitivity: components["schemas"]["Sensitivity"];
            /** Status */
            status: string;
        };
        /**
         * TrialPage
         * @description Both None: there is no trial, so the page is the start of one.
         */
        TrialPage: {
            /** Has Saved Pictures */
            has_saved_pictures: boolean;
            new: components["schemas"]["TrialView"] | null;
            /** Sample Pictures */
            sample_pictures: number;
            with_result: components["schemas"]["TrialView"] | null;
        };
        /** TrialPictureOut */
        TrialPictureOut: {
            /** File Name */
            file_name: string | null;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            label: components["schemas"]["TrialLabel"] | null;
            /** Left Out */
            left_out: boolean;
            origin: components["schemas"]["PictureOrigin"];
            /** Position */
            position: number;
            /** Skipped */
            skipped: boolean;
            /** Taken At */
            taken_at: string | null;
        };
        /** TrialResultOut */
        TrialResultOut: {
            /** Checked */
            checked: number;
            /** Figures */
            figures: components["schemas"]["SensitivityFigures"][];
            /** Model Changed Since */
            model_changed_since: boolean;
            /** Not Checked */
            not_checked: number;
            /** Not Checked Reasons */
            not_checked_reasons: components["schemas"]["MissedPictures"][];
            /** Persistence S */
            persistence_s: number;
            run: components["schemas"]["TrialRunOut"];
        };
        /** TrialRunOut */
        TrialRunOut: {
            /** Done */
            done: number;
            /** Finished At */
            finished_at: string | null;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Left S */
            left_s: number | null;
            /** Model Version */
            model_version: string | null;
            /** Sample */
            sample: boolean;
            /** Started At */
            started_at: string | null;
            state: components["schemas"]["TrialRunState"];
            stop_reason: components["schemas"]["MissReason"] | null;
            /** Total */
            total: number;
        };
        /**
         * TrialRunState
         * @enum {string}
         */
        TrialRunState: "running" | "stopped" | "finished" | "cancelled";
        /**
         * TrialState
         * @enum {string}
         */
        TrialState: "preparing" | "running" | "stopped" | "result";
        /** TrialView */
        TrialView: {
            change_blocked_by: components["schemas"]["TrialBlock"] | null;
            counts: components["schemas"]["TrialCounts"];
            current_run: components["schemas"]["TrialRunOut"] | null;
            /** Expected Run S */
            expected_run_s: number | null;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Is Example */
            is_example: boolean;
            kind: components["schemas"]["TrialKind"];
            result: components["schemas"]["TrialResultOut"] | null;
            run_blocked_by: components["schemas"]["TrialBlock"] | null;
            state: components["schemas"]["TrialState"];
            /** Usual Gap S */
            usual_gap_s: number | null;
        };
        /**
         * Trouble
         * @description The newest revision that failed or fits poorly, while nothing newer made up for it.
         */
        Trouble: {
            kind: components["schemas"]["TroubleKind"];
            /** Next Revision Label */
            next_revision_label: string | null;
            /**
             * Revision Id
             * Format: uuid
             */
            revision_id: string;
            /** Revision Label */
            revision_label: string;
        };
        /**
         * TroubleKind
         * @enum {string}
         */
        TroubleKind: "failed" | "poor_fit";
        /** TrustFolderIn */
        TrustFolderIn: {
            /**
             * Disk Question Id
             * Format: uuid
             */
            disk_question_id: string;
        };
        /**
         * TypedEstimateIn
         * @description "Enter estimates" for one plate, by its number in the file.
         */
        TypedEstimateIn: {
            /**
             * Channels
             * @default []
             */
            channels: components["schemas"]["ChannelIn"][];
            /** Duration S */
            duration_s?: number | null;
            /** Grams Include Waste */
            grams_include_waste?: boolean | null;
            /**
             * Not Used
             * @default []
             */
            not_used: number[];
            /** Plate */
            plate: string;
        };
        /**
         * UndoAvailability
         * @enum {string}
         */
        UndoAvailability: "possible" | "undone" | "impossible";
        /**
         * UndoneAmount
         * @description Equal amounts are "No change": the spool was weighed since.
         */
        UndoneAmount: {
            /** Net G After */
            net_g_after: string | null;
            /** Net G Before */
            net_g_before: string | null;
            spool: components["schemas"]["SpoolRefOut"];
        };
        /** UndoneChange */
        UndoneChange: {
            change: components["schemas"]["LibraryChangeOut"];
            /** Kept */
            kept: components["schemas"]["AnswerLink"][];
        };
        /** UndoneEntry */
        UndoneEntry: {
            /** Changes */
            changes: {
                [key: string]: unknown;
            };
            /**
             * Event Id
             * Format: uuid
             */
            event_id: string;
            /** Facts */
            facts: {
                [key: string]: unknown;
            };
        };
        /**
         * UndoPreview
         * @description What an undo would do, from the present value to the one that comes back.
         */
        UndoPreview: {
            /** Changes */
            changes: {
                [key: string]: unknown;
            };
            /** Facts */
            facts: {
                [key: string]: unknown;
            };
        };
        /**
         * UndoSeveral
         * @description The entries of one action that was made in several tries.
         */
        UndoSeveral: {
            /** Event Ids */
            event_ids: string[];
        };
        /** UndoStateOut */
        UndoStateOut: {
            availability: components["schemas"]["UndoAvailability"];
            /** By Event Id */
            by_event_id: string | null;
            /** By Measured At */
            by_measured_at: string | null;
            /** By Occurred At */
            by_occurred_at: string | null;
            /** Newer Changes */
            newer_changes: {
                [key: string]: unknown;
            };
            /** Reason */
            reason: string | null;
        };
        /** UndoView */
        UndoView: {
            /** Changes */
            changes: {
                [key: string]: unknown;
            };
            /** Detail */
            detail: string;
            /** Event Id */
            event_id: string | null;
            /** Sample Dates Removed */
            sample_dates_removed: boolean;
            /** Sample Hours Removed */
            sample_hours_removed: boolean;
        };
        /**
         * UnitForm
         * @description "Which unit is this file in?": a unit, or what the owner measured.
         */
        UnitForm: {
            /**
             * Also Revision Ids
             * @default []
             */
            also_revision_ids: string[];
            choice?: components["schemas"]["SizeUnit"] | null;
            measured_mm?: components["schemas"]["MeasuredSides-Input"] | null;
            /** Version */
            version: number;
        };
        /** UpdateSpoolRequest */
        UpdateSpoolRequest: {
            /** Bought Net G */
            bought_net_g?: string | null;
            /** Brand */
            brand?: string | null;
            /** Colour Hex */
            colour_hex?: string | null;
            /** Colour Name */
            colour_name?: string | null;
            /** Family */
            family?: string | null;
            /** Finish */
            finish?: string | null;
            /** Label */
            label: string;
            /** Lot */
            lot?: string | null;
            /** Material */
            material: string;
            /** Notes */
            notes?: string | null;
            /** Price */
            price?: string | null;
            /** Version */
            version: number;
        };
        /** UploadedPicture */
        UploadedPicture: {
            outcome: components["schemas"]["AddOutcome"];
            /** Picture Id */
            picture_id: string | null;
            reason: components["schemas"]["SkipReason"] | null;
        };
        /** UploadOut */
        UploadOut: {
            /** Batch Id */
            batch_id: string | null;
            /** Records */
            records: components["schemas"]["ImportOut"][];
            /** Rejected */
            rejected: components["schemas"]["RejectedFileOut"][];
        };
        /** UsageLineRequest */
        UsageLineRequest: {
            /** After Weigh In G */
            after_weigh_in_g?: string | null;
            /** Channel */
            channel?: number | null;
            /** Grams */
            grams?: string | null;
            /**
             * Part After Unknown
             * @default false
             */
            part_after_unknown: boolean;
            /** @default manual */
            provenance: components["schemas"]["Provenance"];
            /** Spool Id */
            spool_id?: string | null;
        };
        /** UsageLineView */
        UsageLineView: {
            /** After Weigh In G */
            after_weigh_in_g: string | null;
            /** Channel */
            channel: number | null;
            /** Grams */
            grams: string | null;
            /**
             * Part After Unknown
             * @default false
             */
            part_after_unknown: boolean;
            provenance: components["schemas"]["Provenance"];
            /** Spool Id */
            spool_id: string | null;
        };
        /** UsageRow */
        UsageRow: {
            /** Has Newer Changes */
            has_newer_changes: boolean | null;
            kind: components["schemas"]["StoredKind"];
            /** Size Bytes */
            size_bytes: number | null;
        };
        /**
         * UseAgainRequest
         * @description ``new_label`` for when another spool in use has its name by now.
         */
        UseAgainRequest: {
            /** New Label */
            new_label?: string | null;
        };
        /** UseAgainResult */
        UseAgainResult: {
            /** Net G */
            net_g: string | null;
            spool: components["schemas"]["SpoolRefOut"];
        };
        /**
         * UsedThings
         * @description What a run used, as things and numbers: "2 revisions". Never a question or a note.
         */
        UsedThings: {
            /** Count */
            count: number;
            /** Kind */
            kind: string;
        };
        /**
         * UsedUpObstacle
         * @description Why a spool can't be marked as used up. The first that applies, in this order.
         * @enum {string}
         */
        UsedUpObstacle: "open_reservations" | "print_running" | "print_not_confirmed" | "grams_unknown";
        /**
         * UsedUpResult
         * @description ``event_id`` null: all of them were used up already.
         */
        UsedUpResult: {
            /** Event Id */
            event_id: string | null;
            /** Spools */
            spools: components["schemas"]["UsedUpSpool"][];
        };
        /** UsedUpRow */
        UsedUpRow: {
            amount: components["schemas"]["AmountOut"];
            /** Brand */
            brand: string | null;
            /**
             * Retired At
             * Format: date-time
             */
            retired_at: string;
            spool: components["schemas"]["SpoolRefOut"];
        };
        /**
         * UsedUpSpool
         * @description ``left``: the slot that it was in, which it leaves in the same step.
         */
        UsedUpSpool: {
            left: components["schemas"]["SlotRefOut"] | null;
            /** Net G */
            net_g: string | null;
            spool: components["schemas"]["SpoolRefOut"];
        };
        /**
         * ValueKind
         * @enum {string}
         */
        ValueKind: "grams" | "millimetres" | "percent" | "count" | "seconds" | "bytes" | "day" | "instant" | "words";
        /** VersionRequest */
        VersionRequest: {
            /** Version */
            version: number;
        };
        /**
         * WaitingBecause
         * @description Why a result that the owner saved isn't counted.
         * @enum {string}
         */
        WaitingBecause: "same_print" | "merged" | "changed";
        /**
         * WaitingFor
         * @description Why the main button can't add yet.
         * @enum {string}
         */
        WaitingFor: "reading" | "answer" | "parts" | "plate" | "plate_contents" | "nothing_to_add";
        /** WaitingPrint */
        WaitingPrint: {
            attempt: components["schemas"]["AttemptView"];
            /** Basis */
            basis: string;
            /** Lines */
            lines: components["schemas"]["FormLine"][];
            reason: components["schemas"]["NeedsNumber"] | null;
        };
        /**
         * WaitingWork
         * @description What doesn't happen while a part of the background work stands still.
         * @enum {string}
         */
        WaitingWork: "printer" | "files" | "ai";
        /**
         * Watched
         * @description The side column: what is watched now.
         */
        Watched: {
            camera: components["schemas"]["WatchedCamera"] | null;
            detection: components["schemas"]["WatchedDetection"];
            /** Kinds */
            kinds: number;
            /** Muted */
            muted: components["schemas"]["MutedKind"][];
            printer: components["schemas"]["WatchedPrinter"] | null;
        };
        /** WatchedCamera */
        WatchedCamera: {
            /** Has Camera */
            has_camera: boolean;
            /** Is Fresh */
            is_fresh: boolean;
            /** Last Picture At */
            last_picture_at: string | null;
        };
        /** WatchedDetection */
        WatchedDetection: {
            /** Attempt Id */
            attempt_id: string | null;
            /** Blocked By */
            blocked_by: string | null;
            /** Is On */
            is_on: boolean;
        };
        /**
         * WatchedOut
         * @description ``other_disk`` waits for the owner's answer (``trust-root``); "try again" is a new scan.
         */
        WatchedOut: {
            /** Disk Question Id */
            disk_question_id: string | null;
            /** Duplicate Files */
            duplicate_files: string[];
            /** Last Scan At */
            last_scan_at: string | null;
            /** Last Successful Scan At */
            last_successful_scan_at: string | null;
            /** Missing Files */
            missing_files: string[];
            /** Name */
            name: string;
            /** Preview Accepted At */
            preview_accepted_at: string | null;
            /** Proposed Files */
            proposed_files: number;
            /** Skipped */
            skipped: string[];
            state: components["schemas"]["filamentry__imports__watched_disk__FolderState"];
            /** State Since */
            state_since: string | null;
            /** Subfolders */
            subfolders: components["schemas"]["WatchedSubfolderOut"][];
        };
        /** WatchedPlaceOut */
        WatchedPlaceOut: {
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Path */
            path: string;
        };
        /**
         * WatchedPrinter
         * @description The words of the header, as a code.
         */
        WatchedPrinter: {
            /** Paused Until */
            paused_until: string | null;
            /** Since */
            since: string | null;
            /** State */
            state: string;
        };
        /**
         * WatchedSubfolderOut
         * @description A share inside the watched folder that waits. ``other_disk``: "Part of it is on another
         *     disk"; every other state: "Part of it is offline". "Try again" is a new scan.
         */
        WatchedSubfolderOut: {
            /** Path */
            path: string;
            /** Question Id */
            question_id: string | null;
            state: components["schemas"]["SubfolderState"];
            /** State Since */
            state_since: string | null;
        };
        /**
         * WeighedWhen
         * @description The owner's answer when a print was using the spool ("After weighing during a print", D4).
         * @enum {string}
         */
        WeighedWhen: "before" | "after_start" | "after_end" | "not_sure";
        /**
         * WeighingQuestion
         * @description The spool was weighed during the print, or at a moment that may lie before its end.
         */
        WeighingQuestion: {
            /** First Part G */
            first_part_g: string | null;
            /** Net G */
            net_g: string | null;
            /** Seen Running */
            seen_running: boolean;
            /**
             * Weighed At
             * Format: date-time
             */
            weighed_at: string;
        };
        /**
         * WeighPreview
         * @description What saving would do, and the question that has to be answered or seen first.
         *
         *     ``after`` null: it can't be saved (``below_empty``). ``delta_g`` null: the amount was or stays
         *     unknown. ``other_spool_stays_open``: "Yes" settles the print for this spool only.
         */
        WeighPreview: {
            after: components["schemas"]["AmountOut"] | null;
            before: components["schemas"]["AmountOut"];
            /** Below Empty By G */
            below_empty_by_g: string | null;
            /** Delta G */
            delta_g: string | null;
            /** Holds */
            holds: components["schemas"]["HoldOut"][];
            measures: components["schemas"]["MeasuredOut"] | null;
            not_counted: components["schemas"]["NotCountedReason"] | null;
            /** Other Spool Stays Open */
            other_spool_stays_open: boolean;
            /** Prints */
            prints: components["schemas"]["PrintInQuestion"][];
            question: components["schemas"]["WeighQuestion"] | null;
            /** Reading Net G */
            reading_net_g: string | null;
            spool: components["schemas"]["SpoolRefOut"];
            /** Used G */
            used_g: string | null;
        };
        /**
         * WeighQuestion
         * @description In the order of D4, "Which question comes with a weighing". One at a time.
         * @enum {string}
         */
        WeighQuestion: "below_empty" | "print_running" | "measured_print" | "unconfirmed_prints" | "heavier" | "short";
        /**
         * WeighRequest
         * @description Give ``gross_g`` (the weight on the scale) or ``stated_net_g`` (grams the owner types).
         *
         *     ``corrects_amount``: "The number was wrong". ``seen_question`` is the one the page showed when
         *     Save was pressed, and ``seen_attempt_id`` the print it was about. ``seen_attempt_ids``: every
         *     print in ``WeighPreview.prints`` of the preview that the page showed; an ended print that isn't
         *     among them is asked about first. ``for_attempt_id``: opened from the result form of this print,
         *     which then isn't asked about.
         */
        WeighRequest: {
            /**
             * Corrects Amount
             * @default false
             */
            corrects_amount: boolean;
            /** For Attempt Id */
            for_attempt_id?: string | null;
            /** Gross G */
            gross_g?: string | null;
            /**
             * Heavier Is Right
             * @default false
             */
            heavier_is_right: boolean;
            /** Note */
            note?: string | null;
            /** Seen Attempt Id */
            seen_attempt_id?: string | null;
            /**
             * Seen Attempt Ids
             * @default []
             */
            seen_attempt_ids: string[];
            seen_question?: components["schemas"]["WeighQuestion"] | null;
            /** Stated Net G */
            stated_net_g?: string | null;
            /** Tare G */
            tare_g?: string | null;
            /** Use For Print */
            use_for_print?: boolean | null;
            when?: components["schemas"]["WeighedWhen"] | null;
        };
        /**
         * WeighResult
         * @description ``event_id`` is the entry in the history, for Undo.
         */
        WeighResult: {
            after: components["schemas"]["AmountOut"];
            before: components["schemas"]["AmountOut"];
            /** Delta G */
            delta_g: string | null;
            /**
             * Event Id
             * Format: uuid
             */
            event_id: string;
            measures: components["schemas"]["MeasuredOut"] | null;
            not_counted: components["schemas"]["NotCountedReason"] | null;
            /** Reading Net G */
            reading_net_g: string | null;
            saved_with: components["schemas"]["SavedWithPrint"] | null;
            spool: components["schemas"]["SpoolRefOut"];
            /**
             * Weigh In Id
             * Format: uuid
             */
            weigh_in_id: string;
        };
        /**
         * Whose
         * @description Which data a backup holds, compared with the data in use.
         * @enum {string}
         */
        Whose: "yours" | "before_restore" | "other_data";
        /**
         * WhyNotFree
         * @enum {string}
         */
        WhyNotFree: "print_running" | "print_not_confirmed" | "print_may_use" | "grams_unknown";
        /**
         * Within
         * @enum {string}
         */
        Within: "today" | "7d" | "30d";
        /**
         * WithoutFilter
         * @description What the same query finds when one filter goes.
         */
        WithoutFilter: {
            /** Filter */
            filter: string;
            /** Models */
            models: number;
            /** Value */
            value: string | null;
        };
        /** WordTakenFor */
        WordTakenFor: {
            filter: components["schemas"]["ChosenFilter"];
            /** Word */
            word: string;
        };
        /** WorkerHealthOut */
        WorkerHealthOut: {
            /** Not Done */
            not_done: components["schemas"]["WaitingWork"][];
            state: components["schemas"]["WorkerState"];
            /** Stopped At */
            stopped_at: string | null;
            /** Waiting Jobs */
            waiting_jobs: number;
        };
        /**
         * WorkerState
         * @enum {string}
         */
        WorkerState: "working" | "stopped" | "unknown";
        /**
         * WrittenAnswer
         * @description Always with a source. ``not_known`` is empty when nothing is missing.
         */
        WrittenAnswer: {
            /** Amounts */
            amounts: components["schemas"]["SpoolAmount"][];
            main_link: components["schemas"]["AnswerLink"] | null;
            /** Not Known */
            not_known: (components["schemas"]["AnswerText"] | components["schemas"]["AnswerValue"] | components["schemas"]["AnswerLink"])[][];
            other_link: components["schemas"]["AnswerLink"] | null;
            /** Sentences */
            sentences: (components["schemas"]["AnswerText"] | components["schemas"]["AnswerValue"] | components["schemas"]["AnswerLink"])[][];
            /** Sources */
            sources: components["schemas"]["AnswerSource"][];
            /** Title */
            title: (components["schemas"]["AnswerText"] | components["schemas"]["AnswerValue"] | components["schemas"]["AnswerLink"])[];
            /** Warnings */
            warnings: string[];
        };
    };
    responses: never;
    parameters: never;
    requestBodies: never;
    headers: never;
    pathItems: never;
}
export type $defs = Record<string, never>;
export interface operations {
    activity_list_events: {
        parameters: {
            query?: {
                action?: string[] | null;
                actor_type?: components["schemas"]["ActorType"][] | null;
                correlation_id?: string[] | null;
                item_id?: string[] | null;
                limit?: number;
                offset?: number;
                q?: string | null;
                result?: components["schemas"]["ActivityResult"][] | null;
                since?: string | null;
                target_type?: string[] | null;
                topic?: components["schemas"]["ActivityTopic"][] | null;
                until?: string | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Page_ActivityEventOut_"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    activity_get_event: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                event_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ActivityEventDetail"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    activity_preview_activity_undo: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                event_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["UndoPreview"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    activity_undo_activity: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                event_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["UndoneEntry"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    activity_get_activity_choices: {
        parameters: {
            query?: {
                action?: string[] | null;
                actor_type?: components["schemas"]["ActorType"][] | null;
                correlation_id?: string[] | null;
                item_id?: string[] | null;
                q?: string | null;
                result?: components["schemas"]["ActivityResult"][] | null;
                since?: string | null;
                target_type?: string[] | null;
                topic?: components["schemas"]["ActivityTopic"][] | null;
                until?: string | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ActivityChoices"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    activity_list_activity_days: {
        parameters: {
            query?: {
                action?: string[] | null;
                actor_type?: components["schemas"]["ActorType"][] | null;
                before?: string | null;
                correlation_id?: string[] | null;
                item_id?: string[] | null;
                q?: string | null;
                result?: components["schemas"]["ActivityResult"][] | null;
                since?: string | null;
                target_type?: string[] | null;
                topic?: components["schemas"]["ActivityTopic"][] | null;
                until?: string | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ActivityDaysOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    activity_list_groups: {
        parameters: {
            query?: {
                action?: string[] | null;
                actor_type?: components["schemas"]["ActorType"][] | null;
                correlation_id?: string[] | null;
                item_id?: string[] | null;
                limit?: number;
                offset?: number;
                q?: string | null;
                result?: components["schemas"]["ActivityResult"][] | null;
                since?: string | null;
                target_type?: string[] | null;
                topic?: components["schemas"]["ActivityTopic"][] | null;
                until?: string | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Page_ActivityGroupOut_"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    activity_list_new_activity: {
        parameters: {
            query?: {
                action?: string[] | null;
                actor_type?: components["schemas"]["ActorType"][] | null;
                correlation_id?: string[] | null;
                item_id?: string[] | null;
                q?: string | null;
                recorded_after?: string | null;
                result?: components["schemas"]["ActivityResult"][] | null;
                since?: string | null;
                target_type?: string[] | null;
                topic?: components["schemas"]["ActivityTopic"][] | null;
                until?: string | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["NewActivityOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    activity_suggest_activity_items: {
        parameters: {
            query: {
                text: string;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["KnownItemOut"][];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_ask_question: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AskRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AskResult"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_get_answer: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                run_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AskResult"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_apply_filters: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["FiltersRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Answer"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_keep_automatic_tags: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AutomaticTagsRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AutomaticTagsChanged"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_put_back_automatic_tags: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AutomaticTagsRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AutomaticTagsChanged"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_undo_automatic_tags: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AutomaticTagsRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AutomaticTagsChanged"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_get_library_change: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                change_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["LibraryChangeOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_accept_library_change: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                change_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AcceptChangeRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["LibraryChangeOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_close_change_panel: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                change_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ChangePanelRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["LibraryChangeOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_open_change_panel: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                change_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ChangePanelRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["LibraryChangeOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_turn_down_library_change: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                change_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["LibraryChangeOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_undo_library_change: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                change_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["UndoneChange"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_get_controls: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ControlsOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_update_controls: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ControlsUpdate"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ControlsOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_decide_description: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                suggestion_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["DescriptionDecision"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SuggestedDescription"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_get_detection: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["DetectionOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_get_coverage: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                attempt_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["CoverageOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_get_detection_page: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["DetectionPage"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_get_print_coverage: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                attempt_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PrintCoverageOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_list_samples: {
        parameters: {
            query: {
                attempt_id: string;
                limit?: number;
                offset?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Page_SampleOut_"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_get_sample_frame: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                sample_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_update_detection_settings: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["DetectionSettingsUpdate"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["DetectionSettingsOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_switch_detection: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["DetectionSwitchUpdate"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["DetectionSwitchOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_try_detection_again: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["DetectionTry"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_get_latest_runs: {
        parameters: {
            query?: {
                all_waiting?: boolean;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["LatestRuns"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_search_by_meaning: {
        parameters: {
            query: {
                q: string;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["MeaningResults"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_suggest_description: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                model_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RunRow"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_get_suggestions_of_model: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                model_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SuggestionsOfModel"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_get_summary: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                model_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SummaryOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_list_proposals: {
        parameters: {
            query?: {
                kind?: components["schemas"]["ProposalKind"] | null;
                limit?: number;
                model_id?: string | null;
                offset?: number;
                status?: components["schemas"]["ProposalStatus"] | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Page_ProposalOut_"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_accept_proposal: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                proposal_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AcceptRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProposalOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_reject_proposal: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                proposal_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProposalOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_undo_proposal: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                proposal_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProposalOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_decide_proposals: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["DecisionsRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["DecisionResults"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_ask_question_about: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["QuestionRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AskedQuestion"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_get_question: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                run_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AskedQuestion"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_cancel_question: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                run_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AskedQuestion"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_list_runs: {
        parameters: {
            query?: {
                limit?: number;
                offset?: number;
                status?: components["schemas"]["RunStatus"] | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Page_RunOut_"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_get_run: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                run_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RunOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_cancel_run: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                run_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RunOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_continue_run: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                run_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RunRow"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_get_run_details: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                run_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RunDetails"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_retry_run: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                run_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RunOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_put_back_runs: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RunsPutBackRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RunsPutBack"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_list_saved_prints: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SavedPrints"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_save_next_print: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SavePrintRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SavedPrintOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_delete_saved_pictures: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                saved_print_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["DeletedPictures"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_stop_saving_print: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                saved_print_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SavedPrintOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_get_ai_settings: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AiSettingsPage"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_update_ai_settings: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AiSettingsUpdate"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AiSettingsSaved"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_get_status: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["StatusOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_check_status: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["StatusOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_request_suggestions: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SuggestRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RunList"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_suggest_tags: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["TagRunRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TagRunStarted"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_preview_tag_run: {
        parameters: {
            query?: {
                model_ids?: string[] | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TagRunPreview"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_list_tag_suggestions: {
        parameters: {
            query?: {
                limit?: number;
                offset?: number;
                show?: components["schemas"]["SuggestionView"];
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SuggestedTags"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_allow_tags_again: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AllowAgainRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AllowedAgain"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_decide_tag_suggestions: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["TagDecisionsRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TagDecisionResults"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_test_connection: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ConnectionTest"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_get_trial_page: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TrialPage"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_start_new_trial: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["NewTrialRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TrialPage"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_remove_trial: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                trial_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TrialPage"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_label_trial_pictures: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                trial_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["LabelsRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ChangedPictures"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_list_trial_mistakes: {
        parameters: {
            query: {
                limit?: number;
                offset?: number;
                sensitivity: components["schemas"]["Sensitivity"];
                show?: components["schemas"]["MistakeSort"] | null;
            };
            header?: never;
            path: {
                trial_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TrialMistakes"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_list_trial_pictures: {
        parameters: {
            query?: {
                limit?: number;
                offset?: number;
                show?: components["schemas"]["PictureView"];
            };
            header?: never;
            path: {
                trial_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Page_TrialPictureOut_"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_get_trial_picture_file: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                picture_id: string;
                trial_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_delete_trial_pictures: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                trial_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PictureIds"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ChangedPictures"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_add_pictures_of_alert: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                trial_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["FromAlertRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AddedPictures"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_add_pictures_of_saved_print: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                trial_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["FromSavedPrintRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AddedPictures"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_leave_out_trial_pictures: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                trial_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PictureIds"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ChangedPictures"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_put_back_trial_pictures: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                trial_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PictureIds"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ChangedPictures"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_remove_new_trial_pictures: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                trial_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ChangedPictures"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_run_trial_again: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                trial_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TrialRunOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_cancel_trial_run: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                trial_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TrialRunOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_continue_trial_run: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                trial_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TrialRunOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_list_trials: {
        parameters: {
            query?: {
                limit?: number;
                offset?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Page_TrialOut_"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_create_trial: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["TrialCreate"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TrialOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_get_trial: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                trial_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TrialOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_delete_trial: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                trial_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_run_trial: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                trial_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TrialOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_add_trial_frame: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                trial_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "multipart/form-data": components["schemas"]["Body_ai_add_trial_frame"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TrialOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    ai_upload_trial_picture: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                trial_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "multipart/form-data": components["schemas"]["Body_ai_upload_trial_picture"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["UploadedPicture"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    alerts_list_alerts: {
        parameters: {
            query?: {
                attempt_id?: string | null;
                kind?: components["schemas"]["AlertKind"][] | null;
                limit?: number;
                new_only?: boolean;
                offset?: number;
                q?: string;
                since?: string | null;
                to_look_at?: boolean;
                today?: boolean;
                until?: string | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AlertList"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    alerts_get_alert: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                alert_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AlertDetail"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    alerts_answer_alert: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                alert_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AnswerRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AlertDetail"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    alerts_delete_alert_pictures: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                alert_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PicturesDeleted"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    alerts_set_alert_seen: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                alert_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SeenRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AlertDetail"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    alerts_list_alert_kinds: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Page_KindChoiceView_"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    alerts_set_alert_kind: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                kind: components["schemas"]["AlertKind"];
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["KindChoiceRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Page_KindChoiceView_"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    alerts_mark_alerts: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["MarksRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["MarksResult"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    alerts_get_picture_keeping: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PictureKeepingView"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    alerts_set_picture_keeping: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PictureKeepingRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PictureKeepingView"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    alerts_preview_picture_keeping: {
        parameters: {
            query?: {
                keep_pictures_s?: number | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PictureKeepingPreview"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    alerts_get_alert_picture: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                picture_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    alerts_mark_all_alerts_seen: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AllSeenRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AllSeenResult"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    alerts_get_alert_summary: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AlertSummary"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    auth_change_password: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ChangePasswordRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PasswordChanged"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    auth_read_session: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SessionState"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    auth_set_up: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SetupRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SessionState"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    auth_look_up_setup: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                key: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SetupOutcome"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    auth_sign_in: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SignInRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SessionState"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    auth_sign_out: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SessionState"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    auth_sign_out_everywhere: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SessionState"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    catalogue_archive: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ArchiveRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["BulkAnswer"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    catalogue_get_choices: {
        parameters: {
            query?: {
                archived_only?: boolean;
                collection_ids?: string[];
                colours?: string[];
                creators?: string[];
                estimates?: components["schemas"]["EstimateChoice"][];
                exact?: boolean;
                favourites_only?: boolean;
                fits?: components["schemas"]["FitState"][];
                fits_on_hand?: components["schemas"]["SpoolScope"] | null;
                last_results?: components["schemas"]["ResultChoice"][];
                licence_groups?: components["schemas"]["LicenceGroup"][];
                loaded_only?: boolean;
                materials?: string[];
                max_grams?: string | null;
                max_size_mm?: number | string | null;
                min_size_mm?: number | string | null;
                part_count?: components["schemas"]["PartCount"] | null;
                printed_within?: components["schemas"]["PrintedWithin"] | null;
                printers?: string[];
                recent_only?: boolean;
                reverse?: boolean;
                sizes?: components["schemas"]["SizeClass"][];
                sort?: components["schemas"]["SavedSort"] | null;
                source_kinds?: components["schemas"]["SourceKind-Input"][];
                tag_ids?: string[];
                text?: string | null;
                without_collection?: boolean;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["CatalogueChoices"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    catalogue_compare_revisions: {
        parameters: {
            query: {
                a: string;
                b: string;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ModelComparison"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    catalogue_get_contents: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["CatalogueContents"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    catalogue_get_facts: {
        parameters: {
            query: {
                model_ids: string[];
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ModelFacts"][];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    catalogue_get_fits: {
        parameters: {
            query?: {
                archived_only?: boolean;
                collection_ids?: string[];
                colours?: string[];
                creators?: string[];
                estimates?: components["schemas"]["EstimateChoice"][];
                exact?: boolean;
                favourites_only?: boolean;
                fits?: components["schemas"]["FitState"][];
                fits_on_hand?: components["schemas"]["SpoolScope"] | null;
                last_results?: components["schemas"]["ResultChoice"][];
                licence_groups?: components["schemas"]["LicenceGroup"][];
                loaded_only?: boolean;
                materials?: string[];
                max_grams?: string | null;
                max_size_mm?: number | string | null;
                min_size_mm?: number | string | null;
                part_count?: components["schemas"]["PartCount"] | null;
                printed_within?: components["schemas"]["PrintedWithin"] | null;
                printers?: string[];
                recent_only?: boolean;
                reverse?: boolean;
                sizes?: components["schemas"]["SizeClass"][];
                sort?: components["schemas"]["SavedSort"] | null;
                source_kinds?: components["schemas"]["SourceKind-Input"][];
                tag_ids?: string[];
                text?: string | null;
                without_collection?: boolean;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["FitsAnswer"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    catalogue_check_again: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["CheckAgain"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["CheckedAgain"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    catalogue_get_grams: {
        parameters: {
            query?: {
                archived_only?: boolean;
                collection_ids?: string[];
                colours?: string[];
                creators?: string[];
                estimates?: components["schemas"]["EstimateChoice"][];
                exact?: boolean;
                favourites_only?: boolean;
                fits?: components["schemas"]["FitState"][];
                fits_on_hand?: components["schemas"]["SpoolScope"] | null;
                last_results?: components["schemas"]["ResultChoice"][];
                licence_groups?: components["schemas"]["LicenceGroup"][];
                loaded_only?: boolean;
                materials?: string[];
                max_grams?: string | null;
                max_size_mm?: number | string | null;
                min_size_mm?: number | string | null;
                part_count?: components["schemas"]["PartCount"] | null;
                printed_within?: components["schemas"]["PrintedWithin"] | null;
                printers?: string[];
                recent_only?: boolean;
                reverse?: boolean;
                sizes?: components["schemas"]["SizeClass"][];
                sort?: components["schemas"]["SavedSort"] | null;
                source_kinds?: components["schemas"]["SourceKind-Input"][];
                tag_ids?: string[];
                text?: string | null;
                without_collection?: boolean;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GramsAnswer"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    catalogue_list_models: {
        parameters: {
            query?: {
                archived_only?: boolean;
                collection_ids?: string[];
                colours?: string[];
                creators?: string[];
                estimates?: components["schemas"]["EstimateChoice"][];
                exact?: boolean;
                favourites_only?: boolean;
                fits?: components["schemas"]["FitState"][];
                fits_on_hand?: components["schemas"]["SpoolScope"] | null;
                last_results?: components["schemas"]["ResultChoice"][];
                licence_groups?: components["schemas"]["LicenceGroup"][];
                limit?: number;
                loaded_only?: boolean;
                materials?: string[];
                max_grams?: string | null;
                max_size_mm?: number | string | null;
                min_size_mm?: number | string | null;
                offset?: number;
                part_count?: components["schemas"]["PartCount"] | null;
                printed_within?: components["schemas"]["PrintedWithin"] | null;
                printers?: string[];
                recent_only?: boolean;
                reverse?: boolean;
                sizes?: components["schemas"]["SizeClass"][];
                sort?: components["schemas"]["SavedSort"] | null;
                source_kinds?: components["schemas"]["SourceKind-Input"][];
                tag_ids?: string[];
                text?: string | null;
                without_collection?: boolean;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["CatalogueList"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    catalogue_delete_model: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                model_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ModelDeleted"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    catalogue_get_deletion: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                model_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["DeletionOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    catalogue_get_model_files: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                model_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ModelFiles"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    catalogue_get_model_page: {
        parameters: {
            query?: {
                rev?: string | null;
            };
            header?: never;
            path: {
                model_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ModelPage"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    catalogue_delete_revision: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                revision_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Done"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    catalogue_get_slots: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["LoadedSpools"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    catalogue_get_suggestions: {
        parameters: {
            query: {
                text: string;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["CatalogueSuggestions"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    filament_list_filament: {
        parameters: {
            query?: {
                colour?: string[];
                free?: string | null;
                loaded?: boolean;
                material?: string[];
                needs?: boolean;
                q?: string;
                sort?: components["schemas"]["SpoolSort"];
                usedup?: boolean;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["FilamentList"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    filament_mark_labels_printed: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SpoolsRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["LabelsPrinted"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    filament_get_new_spool: {
        parameters: {
            query?: {
                brand?: string | null;
                colour?: string | null;
                material?: string | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["NewSpoolStart"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    filament_preview_filament_left: {
        parameters: {
            query: {
                gross_g: string;
                tare_g: string;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["FilamentLeft"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    filament_get_slots: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["FilamentSlots"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    filament_change_slot: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SlotChangeRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SlotChanged"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    filament_answer_slot_colour: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ColourAnswerRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SlotColourKept"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    filament_move_late_swap: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["LateSwapRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["LateSwapResult"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    filament_preview_late_swap: {
        parameters: {
            query: {
                attempt_id: string[];
                from_spool_id: string[];
                settlement_number: number[];
                to_spool_id: string;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["LateSwapResult"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    filament_preview_slot_change: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SlotChangeRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SlotPreview"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    filament_get_spool_page: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                spool_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SpoolPage"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    filament_delete_spool: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                spool_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["DeletedSpool"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    filament_preview_adjustment: {
        parameters: {
            query: {
                grams: string;
                kind: components["schemas"]["EntryKind"];
            };
            header?: never;
            path: {
                spool_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AmountPreview"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    filament_list_spool_history: {
        parameters: {
            query?: {
                limit?: number;
                offset?: number;
            };
            header?: never;
            path: {
                spool_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Page_HistoryLineOut_"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    filament_use_spool_again: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                spool_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["UseAgainRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["UseAgainResult"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    filament_add_weigh_in: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                spool_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["WeighRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["WeighResult"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    filament_preview_weigh_in: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                spool_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["WeighRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["WeighPreview"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    filament_undo_entry: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                event_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["filamentry__filament__schemas_actions__UndoRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["filamentry__filament__schemas_actions__UndoResult"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    filament_preview_undo: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                event_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["filamentry__filament__schemas_actions__UndoRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["filamentry__filament__schemas_actions__UndoResult"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    filament_mark_used_up: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SpoolsRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["UsedUpResult"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    filament_get_spool_to_weigh: {
        parameters: {
            query?: {
                not?: string[] | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SpoolToWeigh"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_accept_estimate: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                estimate_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PlateOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_choose_figure_value: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                estimate_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ChooseValueIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PlateOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_confirm_figures: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                estimate_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ConfirmFiguresIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PlateOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_answer_shape_question: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                estimate_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ShapeAnswerIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PlateOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_use_figures: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                estimate_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PlateOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_list_import_files: {
        parameters: {
            query?: {
                folder_id?: string | null;
                from?: components["schemas"]["SourceFilter"] | null;
                ids?: string[] | null;
                limit?: number;
                offset?: number;
                sort?: components["schemas"]["ImportSort"];
                status?: components["schemas"]["StatusFilter"] | null;
                text?: string | null;
                within?: components["schemas"]["Within"] | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ImportListOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_get_import_file: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                import_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ImportDetailOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_add_import: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                import_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AddIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AddedOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_change_import_draft: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                import_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["DraftChangeIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ImportDetailOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_keep_imports_apart: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                import_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ImportDetailOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_read_import_again: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                import_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ImportDetailOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_take_back_import: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                import_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ImportDetailOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_undo_import_replacement: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                import_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ImportDetailOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_discard_imports: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ImportIdsIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["DiscardedOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_put_back_imports: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ImportIdsIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_list_folders: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["FolderOut"][];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_watch_folder: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["NewFolderIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["FolderOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_get_folder: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                folder_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["FolderOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_unwatch_folder: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                folder_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_change_folder: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                folder_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ChangeFolderIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["FolderOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_answer_folder_question: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                folder_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["FolderAnswerIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["FolderOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_check_folder: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                folder_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_end_folder_check: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                folder_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_set_folder_file_place: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                file_id: string;
                folder_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["filamentry__imports__folders__schemas__NewPlaceIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_get_first_look: {
        parameters: {
            query?: {
                limit?: number;
                offset?: number;
                standing?: components["schemas"]["GroupStanding"] | null;
                text?: string | null;
            };
            header?: never;
            path: {
                folder_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["FirstLookOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_drop_first_look: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                folder_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_choose_in_first_look: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                folder_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["FirstLookChoicesIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_add_from_first_look: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                folder_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["FirstLookAddIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_list_known_folder_files: {
        parameters: {
            query?: {
                limit?: number;
                offset?: number;
            };
            header?: never;
            path: {
                folder_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Page_FolderFileOut_"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_list_left_out_files: {
        parameters: {
            query?: {
                limit?: number;
                offset?: number;
            };
            header?: never;
            path: {
                folder_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Page_LeftOutOut_"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_bring_back_folder_file: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                folder_id: string;
                left_out_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_list_new_folder_files: {
        parameters: {
            query?: {
                limit?: number;
                offset?: number;
            };
            header?: never;
            path: {
                folder_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Page_FolderFileOut_"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_check_all_folders: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_get_folder_tree: {
        parameters: {
            query?: {
                under?: string | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["FolderTreeOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_create_model_draft: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["NewModelDraftIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ModelDraftOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_get_model_draft: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                draft_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ModelDraftOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_drop_model_draft: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                draft_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_change_model_draft: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                draft_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["DraftChangeIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ModelDraftOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_save_model_draft: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                draft_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SaveModelDraftIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SavedDraftOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_list_model_plates: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                model_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ModelPlatesOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_create_manual_plate: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PlateIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PlateOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_get_plate: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                plate_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PlateOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_replace_plate_contents: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                plate_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PlateContentsIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PlateOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_list_estimates: {
        parameters: {
            query?: {
                limit?: number;
                offset?: number;
            };
            header?: never;
            path: {
                plate_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Page_EstimateOut_"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_add_manual_estimate: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                plate_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ManualEstimateIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PlateOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_list_plate_figures: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                plate_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["FigureSetOut"][];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_set_filament_names: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                plate_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["FilamentNamesIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PlateOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_answer_project_question: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                plate_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ProjectAnswerIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PlateOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_get_progress: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ImportProgress"] | null;
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_link_project_parts: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                project_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ProjectPartsIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_list_imports: {
        parameters: {
            query?: {
                batch_id?: string | null;
                limit?: number;
                offset?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Page_ImportOut_"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_get_import: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                record_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ImportOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_answer_belongs_to: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                record_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["BelongsToIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ImportOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_cancel_duplicate_import: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                record_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ImportOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_keep_duplicate_import: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                record_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ImportOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_answer_parts: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                record_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PartsAnswerIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ImportOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_retry_import: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                record_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ImportOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_answer_revision: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                record_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RevisionAnswerIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ImportOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_upload_files: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "multipart/form-data": components["schemas"]["Body_imports_upload_files"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["UploadOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_upload_import: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "multipart/form-data": components["schemas"]["Body_imports_upload_import"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ImportRowOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_replace_import_file: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                import_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "multipart/form-data": components["schemas"]["Body_imports_replace_import_file"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ImportDetailOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_upload_sliced_file: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                import_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "multipart/form-data": components["schemas"]["Body_imports_upload_sliced_file"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ImportDetailOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_upload_to_model_draft: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                draft_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "multipart/form-data": components["schemas"]["Body_imports_upload_to_model_draft"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ModelDraftOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_get_watched_folder: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["WatchedOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_list_missing_watched_files: {
        parameters: {
            query?: {
                limit?: number;
                offset?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Page_MissingFileOut_"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_forget_watched_file: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                file_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_use_new_watched_place: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                file_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["filamentry__imports__schemas__NewPlaceIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_preview_watched_folder: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PreviewOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_accept_watched_preview: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AcceptPreviewIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AcceptPreviewOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_scan_watched_folder: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["WatchedOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_answer_watched_subfolder: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SubfolderAnswerIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["WatchedOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    imports_trust_watched_folder: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["TrustFolderIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["WatchedOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    inbox_get_inbox: {
        parameters: {
            query?: {
                from?: string | null;
                kind?: components["schemas"]["AlertKind"][] | null;
                limit?: number;
                offset?: number;
                q?: string;
                to?: string | null;
                to_look_at?: boolean;
                when?: components["schemas"]["InboxWhen"];
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["InboxPage"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    inbox_get_inbox_alert: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                alert_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["InboxDetail"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    inbox_get_watched: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Watched"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_bulk_collections: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["BulkCollections"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["BulkAnswer"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_bulk_favourites: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["BulkFavourites"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["BulkAnswer"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_bulk_tags: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["BulkTags"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["BulkAnswer"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_get_choices: {
        parameters: {
            query?: {
                archived_only?: boolean;
                collection_ids?: string[];
                colours?: string[];
                creators?: string[];
                exact?: boolean;
                favourites_only?: boolean;
                fits?: components["schemas"]["FitState"][];
                include_archived?: boolean;
                last_results?: components["schemas"]["ResultChoice"][];
                licence_groups?: components["schemas"]["LicenceGroup"][];
                materials?: string[];
                max_size_mm?: number | string | null;
                min_size_mm?: number | string | null;
                part_count?: components["schemas"]["PartCount"] | null;
                printed_within?: components["schemas"]["PrintedWithin"] | null;
                printers?: string[];
                recent_only?: boolean;
                reverse?: boolean;
                sizes?: components["schemas"]["SizeClass"][];
                sort?: components["schemas"]["LibrarySort"] | null;
                source_kinds?: components["schemas"]["SourceKind-Input"][];
                tag_ids?: string[];
                text?: string | null;
                without_collection?: boolean;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["FilterChoices"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_list_collections: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["CollectionInfo"][];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_create_collection: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["CollectionCreate"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Change"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_delete_collection: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                collection_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Change"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_rename_collection: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                collection_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["CollectionRename"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Change"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_merge_collections: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                collection_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["MergeInto"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Change"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_mark_collection_opened: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                collection_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_get_counts: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["LibraryCounts"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_get_facets: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["OldFacets"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_download_file: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                model_file_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_get_picture: {
        parameters: {
            query?: {
                small?: boolean;
            };
            header?: {
                "if-none-match"?: string | null;
            };
            path: {
                model_file_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_get_preview: {
        parameters: {
            query?: {
                version?: components["schemas"]["PreviewVersion"];
            };
            header?: {
                "if-none-match"?: string | null;
            };
            path: {
                stored_file_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_get_thumbnail: {
        parameters: {
            query?: never;
            header?: {
                "if-none-match"?: string | null;
            };
            path: {
                stored_file_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_check_link: {
        parameters: {
            query: {
                url: string;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["LinkMatches"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_links_for_file: {
        parameters: {
            query: {
                file_name: string;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["LinkMatches"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_list_models: {
        parameters: {
            query?: {
                archived_only?: boolean;
                collection_ids?: string[];
                colours?: string[];
                creators?: string[];
                exact?: boolean;
                favourites_only?: boolean;
                fits?: components["schemas"]["FitState"][];
                include_archived?: boolean;
                /** @deprecated */
                last_outcome?: components["schemas"]["PrintOutcome"] | null;
                last_results?: components["schemas"]["ResultChoice"][];
                licence_groups?: components["schemas"]["LicenceGroup"][];
                limit?: number;
                /** @deprecated */
                material?: string | null;
                materials?: string[];
                max_size_mm?: number | string | null;
                min_size_mm?: number | string | null;
                offset?: number;
                part_count?: components["schemas"]["PartCount"] | null;
                printed_within?: components["schemas"]["PrintedWithin"] | null;
                printers?: string[];
                recent_only?: boolean;
                reverse?: boolean;
                sizes?: components["schemas"]["SizeClass"][];
                sort?: components["schemas"]["LibrarySort"] | null;
                source_kinds?: components["schemas"]["SourceKind-Input"][];
                tag_ids?: string[];
                text?: string | null;
                without_collection?: boolean;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ModelList"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_create_model: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ModelCreate"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ModelCreated"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_get_model: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                model_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ModelDetail"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_update_model: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                model_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ModelUpdate"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ModelDetail"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_save_details: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                model_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["DetailsForm"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Done"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_download_model_files: {
        parameters: {
            query?: {
                file_id?: string[] | null;
            };
            header?: never;
            path: {
                model_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_set_favourite: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                model_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["FavouriteState"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Done"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_mark_opened: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                model_id: string;
            };
            cookie?: never;
        };
        requestBody?: {
            content: {
                "application/json": components["schemas"]["ModelOpened"] | null;
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Done"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_set_own_tags_only: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                model_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["OwnTagsForm"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Done"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_add_part: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                model_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PartCreate"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Done"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_reorder_parts: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                model_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PartOrder"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Done"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_answer_related: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                model_id: string;
                other_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RelatedForm"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Done"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_set_model_size: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                model_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ModelSizeForm"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Done"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_add_source: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                model_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SourceWrite"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SourceSaved"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_add_tag: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                model_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["NewTag"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Done"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_keep_tag: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                model_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["TagName"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Done"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_set_tag_lock: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                model_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["TagLock"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Done"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_remove_tag: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                model_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["TagName"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Done"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_get_name_offer: {
        parameters: {
            query: {
                model_id: string;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["NameOffer"] | null;
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_decline_name_offer: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["NameDecline"];
            };
        };
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_get_near_misses: {
        parameters: {
            query?: {
                archived_only?: boolean;
                collection_ids?: string[];
                colours?: string[];
                creators?: string[];
                exact?: boolean;
                favourites_only?: boolean;
                fits?: components["schemas"]["FitState"][];
                include_archived?: boolean;
                last_results?: components["schemas"]["ResultChoice"][];
                licence_groups?: components["schemas"]["LicenceGroup"][];
                materials?: string[];
                max_size_mm?: number | string | null;
                min_size_mm?: number | string | null;
                part_count?: components["schemas"]["PartCount"] | null;
                printed_within?: components["schemas"]["PrintedWithin"] | null;
                printers?: string[];
                recent_only?: boolean;
                reverse?: boolean;
                sizes?: components["schemas"]["SizeClass"][];
                sort?: components["schemas"]["LibrarySort"] | null;
                source_kinds?: components["schemas"]["SourceKind-Input"][];
                tag_ids?: string[];
                text?: string | null;
                without_collection?: boolean;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["NearMisses"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_list_other_names: {
        parameters: {
            query?: {
                limit?: number;
                offset?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Page_OtherName_"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_add_other_name: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["OtherNameCreate"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Change"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_delete_other_name: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                name_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Change"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_rename_other_name: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                name_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["OtherNameRename"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Change"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_merge_other_names: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                name_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["MergeInto"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Change"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_update_part: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                part_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PartUpdate"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Done"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_merge_parts: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                part_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PartMerge"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Done"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_add_revision: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                part_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RevisionCreate"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Done"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_split_part: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                part_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PartSplit"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Done"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_list_recent_searches: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RecentSearch"][];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_record_search: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SearchText"];
            };
        };
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_clear_recent_searches: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_update_revision: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                revision_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RevisionUpdate"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Done"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_compare_revisions: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                other_id: string;
                revision_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["filamentry__library__schemas__Comparison"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_save_fit: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                revision_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["FitForm"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Done"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_record_fit: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                revision_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["FitCreate"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Done"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_set_preferred: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                revision_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PreferredState"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Done"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_set_unit: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                revision_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["UnitForm"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Done"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_list_saved_searches: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SavedSearchOut"][];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_create_saved_search: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SavedSearchCreate"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Change"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_update_saved_search: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                search_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SavedSearchUpdate"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Change"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_delete_saved_search: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                search_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Change"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_update_source: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                source_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SourceWrite"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Done"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_remove_source: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                source_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Done"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_mark_source: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                source_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["LinkState-Input"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Done"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_get_suggestions: {
        parameters: {
            query: {
                text: string;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Suggestions"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_decide_tag: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                proposal_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["TagDecision"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Done"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_list_tags: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TagOverview"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_create_tag: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["TagCreate"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Change"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_delete_tag: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                tag_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Change"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_rename_tag: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                tag_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["TagRename"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Change"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_merge_tags: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                tag_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["MergeInto"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Change"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_undo_several: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["UndoSeveral"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["DoneSeveral"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    library_undo: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                event_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Done"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    planner_list_dates: {
        parameters: {
            query?: {
                limit?: number;
                offset?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Page_DatesView_"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    planner_add_dates: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["DatesRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["DatesSaved"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    planner_change_dates: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                date_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["DatesChange"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["DatesSaved"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    planner_remove_dates: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                date_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["DatesRemoved"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    planner_list_items: {
        parameters: {
            query?: {
                limit?: number;
                offset?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Page_PlanItemView_"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    planner_add_item: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ItemRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ItemAdded"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    planner_remove_item: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                project_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ItemRemoval"];
            };
        };
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    planner_get_settings: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SettingsView"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    planner_update_settings: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SettingsRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SettingsSaved"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    planner_preview_undo: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                event_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["UndoView"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    planner_undo: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                event_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["UndoView"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    printer_list_attempts: {
        parameters: {
            query?: {
                limit?: number;
                offset?: number;
                printer_id?: string | null;
                state?: components["schemas"]["AttemptState"] | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Page_AttemptView_"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    printer_log_attempt: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["LogAttemptRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AttemptView"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    printer_get_attempt: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                attempt_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AttemptView"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    printer_get_kept_picture: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                attempt_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "image/jpeg": unknown;
                    "image/png": unknown;
                    "image/svg+xml": unknown;
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    printer_list_model_candidates: {
        parameters: {
            query?: {
                model_id?: string | null;
            };
            header?: never;
            path: {
                attempt_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ModelCandidates"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    printer_confirm_attempt: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                attempt_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ConfirmRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AttemptView"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    printer_preview_confirm: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                attempt_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ConfirmRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ResultEffect"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    printer_edit_attempt_contents: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                attempt_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ContentsRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AttemptView"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    printer_fold_form: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                attempt_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["FoldedRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AttemptView"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    printer_get_result_form: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                attempt_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ResultFormFacts"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    printer_match_attempt: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                attempt_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["MatchRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AttemptView"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    printer_undo_match: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                attempt_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["VersionRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AttemptView"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    printer_merge_attempts: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                attempt_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["MergeRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AttemptView"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    printer_keep_apart: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                attempt_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["OtherPrintRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AttemptView"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    printer_get_attempt_photo: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                attempt_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    printer_put_print_back: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                attempt_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["VersionRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AttemptView"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    printer_remove_print: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                attempt_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["VersionRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AttemptView"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    printer_get_timeline: {
        parameters: {
            query?: {
                limit?: number;
                offset?: number;
            };
            header?: never;
            path: {
                attempt_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Page_StretchView_"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    printer_accept_estimates: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AcceptEstimatesRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AcceptEstimatesResult"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    printer_get_draft_form: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["LogAttemptRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ResultFormFacts"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    printer_preview_log: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["LogAttemptRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ResultEffect"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    printer_list_prints_to_confirm: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PrintsToConfirm"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    printer_get_demo_state: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["DemoState"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    printer_get_page: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PrinterPage"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    printer_list_printers: {
        parameters: {
            query?: {
                limit?: number;
                offset?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Page_PrinterView_"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    printer_get_printer: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                printer_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PrinterView"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    printer_get_camera_frame: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                printer_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "image/jpeg": unknown;
                    "image/png": unknown;
                    "image/svg+xml": unknown;
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    printer_get_connection: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                printer_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ConnectionDetails"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    printer_get_diagnostic_file: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                printer_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "text/plain": unknown;
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    printer_look_now: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                printer_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    printer_set_monitoring: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                printer_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["MonitoringRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PrinterView"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    printer_list_observations: {
        parameters: {
            query?: {
                limit?: number;
                offset?: number;
            };
            header?: never;
            path: {
                printer_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Page_ObservationView_"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    printer_list_prints: {
        parameters: {
            query?: {
                by_hand?: boolean;
                first_day?: string | null;
                last_day?: string | null;
                limit?: number;
                needs_you?: boolean;
                offset?: number;
                order?: components["schemas"]["PrintOrder"];
                result?: components["schemas"]["OwnerResult"][] | null;
                text?: string | null;
                without_model?: boolean;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PrintsPage"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    printer_get_print: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                attempt_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PrintPage"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    printer_get_status: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HeaderStatus"] | null;
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    printer_undo_change: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["filamentry__printer__schemas__UndoRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["filamentry__printer__schemas__UndoResult"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    printer_add_attempt_photo: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                attempt_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "multipart/form-data": components["schemas"]["Body_printer_add_attempt_photo"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AttemptView"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    printer_upload_print_photo: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "multipart/form-data": components["schemas"]["Body_printer_upload_print_photo"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["LoosePhotoView"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    printer_discard_print_photo: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                photo_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    spools_list_spools: {
        parameters: {
            query?: {
                include_retired?: boolean;
                limit?: number;
                low_stock_only?: boolean;
                material?: string | null;
                offset?: number;
                text?: string | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Page_SpoolView_"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    spools_add_spool: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AddSpoolRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SpoolView"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    spools_get_spool: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                spool_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SpoolView"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    spools_update_spool: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                spool_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["UpdateSpoolRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SpoolView"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    spools_adjust_spool: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                spool_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AdjustmentRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AdjustedSpool"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    spools_explain_balance: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                spool_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["BalanceExplanationView"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    spools_list_ledger: {
        parameters: {
            query?: {
                limit?: number;
                offset?: number;
            };
            header?: never;
            path: {
                spool_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Page_LedgerStepView_"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    spools_correct_tare: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path: {
                spool_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["TareRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TareCorrectionView"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    spools_preview_tare: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                spool_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["TareRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TareCorrectionView"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    spools_get_attempt_usage: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                attempt_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AttemptUsageView"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    spools_get_settings: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SpoolSettingsView"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    spools_update_settings: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SpoolSettingsRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SpoolSettingsView"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    spools_list_slots: {
        parameters: {
            query: {
                at?: string | null;
                printer_id: string;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SlotsView"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    storage_get_storage: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["StorageOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    storage_clear_cache: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ClearedOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    storage_get_health: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HealthOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    storage_check_health_now: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HealthOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    storage_clear_previews: {
        parameters: {
            query?: never;
            header: {
                "Idempotency-Key": string;
            };
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ClearedOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    storage_get_disk_state: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["DiskStateOut"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    system_info: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SystemInfo"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    system_look_up_save_outcome: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                key: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SaveOutcome"];
                };
            };
            /** @description Any failure */
            default: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Problem"];
                };
            };
        };
    };
    health_live: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Health"];
                };
            };
        };
    };
    health_ready: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Health"];
                };
            };
        };
    };
}
