// Generated from services/api/openapi/api-v1.json. Do not edit: npm run api:generate

export interface paths {
    "/api/v1/activity": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Events */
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
    "/api/v1/auth/change-password": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Change Password */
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
        /** Set Up */
        post: operations["auth_set_up"];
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
    "/api/v1/library/collections": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Collections */
        get: operations["library_list_collections"];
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
        /** Get Facets */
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
    "/api/v1/library/files/{stored_file_id}/preview": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Preview */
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
    "/api/v1/library/models/{model_id}/archived": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Set Archived */
        put: operations["library_set_archived"];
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
        put?: never;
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
    "/api/v1/printer/attempts/{attempt_id}/candidates": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Match Candidates */
        get: operations["printer_list_match_candidates"];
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
    "/api/v1/printer/attempts/to-confirm": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Attempts To Confirm */
        get: operations["printer_list_attempts_to_confirm"];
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
        /** AcceptEstimatesResult */
        AcceptEstimatesResult: {
            /** Accepted */
            accepted: string[];
            /** Skipped */
            skipped: components["schemas"]["SkippedAttempt"][];
        };
        /** AcceptRequest */
        AcceptRequest: {
            library_filter?: components["schemas"]["LibraryFilter"] | null;
            plate_filter?: components["schemas"]["PlateFilter"] | null;
            /** Value */
            value?: string | null;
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
            /** Corrects Event Id */
            corrects_event_id: string | null;
            /** Correlation Id */
            correlation_id: string | null;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /**
             * Occurred At
             * Format: date-time
             */
            occurred_at: string;
            outcome: components["schemas"]["ActivityOutcome"];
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
        };
        /**
         * ActivityOutcome
         * @enum {string}
         */
        ActivityOutcome: "succeeded" | "failed" | "cancelled" | "proposed" | "rejected";
        /**
         * ActorType
         * @enum {string}
         */
        ActorType: "owner" | "app" | "connector" | "ai";
        /**
         * AiState
         * @description Asleep or unreachable is a different fact from switched off.
         * @enum {string}
         */
        AiState: "ready" | "unknown" | "unreachable" | "refused" | "not_configured" | "switched_off";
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
            shortfalls: components["schemas"]["Shortfall"][];
            /**
             * Suggest For
             * @default []
             */
            suggest_for: components["schemas"]["ModelChoice"][];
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
        /** ArchivedState */
        ArchivedState: {
            /** Archived */
            archived: boolean;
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
        /** AttemptView */
        AttemptView: {
            /** Contents */
            contents: components["schemas"]["ContentView"][];
            /** Elapsed S */
            elapsed_s: number | null;
            /** Ended After */
            ended_after: string | null;
            /** Ended By */
            ended_by: string | null;
            /** Has Photo */
            has_photo: boolean;
            /** History Grams */
            history_grams: string | null;
            /**
             * Id
             * Format: uuid
             */
            id: string;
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
            /** Planned Run Id */
            planned_run_id: string | null;
            /** Plate Id */
            plate_id: string | null;
            /** Possible Duplicate */
            possible_duplicate: boolean;
            /** Printer Id */
            printer_id: string | null;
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
            /** Usage Confirmed */
            usage_confirmed: boolean;
            /** Usage Lines */
            usage_lines: components["schemas"]["UsageLineView"][];
            /** Version */
            version: number;
        };
        /** BestRevision */
        BestRevision: {
            fit: components["schemas"]["FitResult"];
            /** Is Proven */
            is_proven: boolean;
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
        /** BulkChange */
        BulkChange: {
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
        /** BulkDone */
        BulkDone: {
            /** Models */
            models: number;
        };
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
         * Capability
         * @enum {string}
         */
        Capability: "telemetry" | "temperatures" | "progress" | "eta" | "channels" | "camera" | "job_transitions" | "device_alerts";
        /**
         * CapabilitySupport
         * @enum {string}
         */
        CapabilitySupport: "supported" | "unverified" | "temporarily_missing" | "unsupported";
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
        /** ComparedSide */
        ComparedSide: {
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
        /** ConfirmRequest */
        ConfirmRequest: {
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
            /** Notes */
            notes?: string | null;
            outcome?: components["schemas"]["AttemptState"] | null;
            /** Version */
            version: number;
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
            /** Detection Interval S */
            detection_interval_s: number;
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
            /** Detection Interval S */
            detection_interval_s: number;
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
         * @description Simulated prints are left out. A total is null while some print is unchecked.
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
            /** Prints Without Counts */
            prints_without_counts: number;
            /** Simulated Prints */
            simulated_prints: number;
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
        /**
         * DetectionKind
         * @enum {string}
         */
        DetectionKind: "loose_strands" | "lifted_corner" | "part_moved";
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
        /**
         * Done
         * @description The change is stored; read the model again for the new state.
         */
        Done: {
            /**
             * Id
             * Format: uuid
             */
            id: string;
        };
        /** FacetCount */
        FacetCount: {
            /** Count */
            count: number;
            /** Value */
            value: string;
        };
        /**
         * Facets
         * @description Counts among the models that the current query and filters show.
         */
        Facets: {
            /** Archived */
            archived: number;
            /** Collections */
            collections: components["schemas"]["FacetCount"][];
            /** Colours */
            colours: components["schemas"]["FacetCount"][];
            /** Creators */
            creators: components["schemas"]["FacetCount"][];
            /** Favourites */
            favourites: number;
            /** Fits */
            fits: components["schemas"]["FacetCount"][];
            /** Last Outcomes */
            last_outcomes: components["schemas"]["FacetCount"][];
            /** Materials */
            materials: components["schemas"]["FacetCount"][];
            /** Printers */
            printers: components["schemas"]["FacetCount"][];
            /** Proven */
            proven: number;
            /** Recent */
            recent: number;
            /** Tags */
            tags: components["schemas"]["FacetCount"][];
            /** Total */
            total: number;
        };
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
        /** Comparison */
        filamentry__library__schemas__Comparison: {
            first: components["schemas"]["ComparedSide"];
            second: components["schemas"]["ComparedSide"];
            size_difference_mm: components["schemas"]["Size"] | null;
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
        /** FiltersRequest */
        FiltersRequest: {
            library_filter?: components["schemas"]["LibraryFilter"] | null;
            plate_filter?: components["schemas"]["PlateFilter"] | null;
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
         * FitResult
         * @description The owner's latest verdict on a revision. A confirmed fit can outrank a newer revision.
         * @enum {string}
         */
        FitResult: "untested" | "fit_confirmed" | "poor_fit" | "failed";
        /** Health */
        Health: {
            /** Status */
            status: string;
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
         * @enum {string}
         */
        LibrarySort: "relevance" | "recent" | "added" | "updated" | "name";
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
        /** LogAttemptRequest */
        LogAttemptRequest: {
            /** Ended At */
            ended_at?: string | null;
            /** History Grams */
            history_grams?: string | null;
            /**
             * Imported
             * @default false
             */
            imported: boolean;
            /** Name */
            name?: string | null;
            /** Notes */
            notes?: string | null;
            /** Planned Run Id */
            planned_run_id?: string | null;
            /** Plate Id */
            plate_id?: string | null;
            /** Printer Id */
            printer_id?: string | null;
            /** Started At */
            started_at?: string | null;
            /**
             * Status
             * @enum {string}
             */
            status: "started" | "finished" | "failed";
        };
        /** MatchCandidateView */
        MatchCandidateView: {
            /** Exact */
            exact: boolean;
            /**
             * Plate Id
             * Format: uuid
             */
            plate_id: string;
            /** Plate Name */
            plate_name: string | null;
            /** Reasons */
            reasons: string[];
            /** Score */
            score: number;
        };
        /** MatchRequest */
        MatchRequest: {
            /**
             * Not In Library
             * @default false
             */
            not_in_library: boolean;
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
        /** MergeRequest */
        MergeRequest: {
            /**
             * Other Attempt Id
             * Format: uuid
             */
            other_attempt_id: string;
            /** Version */
            version: number;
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
        /** ModelSummary */
        ModelSummary: {
            /**
             * Added At
             * Format: date-time
             */
            added_at: string;
            /** Archived */
            archived: boolean;
            /** Best Revisions */
            best_revisions: components["schemas"]["BestRevision"][];
            /** Collections */
            collections: string[];
            /** Favourite */
            favourite: boolean;
            /** Has Files */
            has_files: boolean;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Is Simple */
            is_simple: boolean;
            last_print: components["schemas"]["PrintOut"] | null;
            /** Link Only */
            link_only: boolean;
            /** Matched */
            matched: {
                [key: string]: string;
            };
            /** Name */
            name: string;
            /** Preview File Id */
            preview_file_id: string | null;
            /** Print Count */
            print_count: number;
            /** Proven */
            proven: boolean;
            size_mm: components["schemas"]["Size"] | null;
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
            /** Paused */
            paused: boolean;
        };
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
        /** Page[ModelSummary] */
        Page_ModelSummary_: {
            /** Items */
            items: components["schemas"]["ModelSummary"][];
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
        /** PartSplit */
        PartSplit: {
            /** First Part Name */
            first_part_name?: string | null;
            /** Name */
            name: string;
            /** Revision Ids */
            revision_ids: string[];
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
        /** PreferredState */
        PreferredState: {
            /** Preferred */
            preferred: boolean;
        };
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
            /**
             * Revision Id
             * Format: uuid
             */
            revision_id: string;
            /** Simulated */
            simulated: boolean;
        };
        /**
         * PrintOutcome
         * @enum {string}
         */
        PrintOutcome: "success" | "failed" | "cancelled" | "unknown";
        /**
         * Problem
         * @description What every failed request returns. ``detail`` is a sentence the owner can act on.
         */
        Problem: {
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
            /**
             * Id
             * Format: uuid
             */
            id: string;
            kind: components["schemas"]["ProposalKind"];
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
        /** RunList */
        RunList: {
            /** Runs */
            runs: components["schemas"]["RunOut"][];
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
         * RunStatus
         * @enum {string}
         */
        RunStatus: "queued" | "running" | "succeeded" | "failed" | "timed_out" | "cancelled";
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
         * Sensitivity
         * @enum {string}
         */
        Sensitivity: "low" | "normal" | "high";
        /** SessionState */
        SessionState: {
            /** Auth Enabled */
            auth_enabled: boolean;
            /** Csrf Token */
            csrf_token?: string | null;
            /** Expires At */
            expires_at?: string | null;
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
            state: components["schemas"]["SessionStatus"];
        };
        /**
         * SessionStatus
         * @enum {string}
         */
        SessionStatus: "setup_required" | "signed_out" | "signed_in";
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
        /** Shortfall */
        Shortfall: {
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
        /** SourceOut */
        SourceOut: {
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Label */
            label: string | null;
            /** Url */
            url: string;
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
        };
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
        /** SuggestedLineView */
        SuggestedLineView: {
            /** Channel */
            channel: number;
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
         * TagAppliedBy
         * @description Who let a proposal become a tag.
         * @enum {string}
         */
        TagAppliedBy: "owner" | "automatic";
        /** TagDecision */
        TagDecision: {
            /** Accept */
            accept: boolean;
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
        /**
         * TagState
         * @enum {string}
         */
        TagState: "manual" | "suggested" | "accepted" | "rejected" | "locked";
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
        /** UsageLineRequest */
        UsageLineRequest: {
            /** After Weigh In G */
            after_weigh_in_g?: string | null;
            /** Channel */
            channel?: number | null;
            /** Grams */
            grams?: string | null;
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
            provenance: components["schemas"]["Provenance"];
            /** Spool Id */
            spool_id: string | null;
        };
        /** VersionRequest */
        VersionRequest: {
            /** Version */
            version: number;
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
                action?: string | null;
                actor_type?: components["schemas"]["ActorType"] | null;
                correlation_id?: string | null;
                limit?: number;
                offset?: number;
                outcome?: components["schemas"]["ActivityOutcome"] | null;
                q?: string | null;
                since?: string | null;
                target_id?: string | null;
                target_type?: string | null;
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
            header?: never;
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
            header?: never;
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
            header?: never;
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
    ai_add_trial_frame: {
        parameters: {
            query?: never;
            header?: never;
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
    auth_change_password: {
        parameters: {
            query?: never;
            header?: never;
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
            header?: never;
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
                "application/json": components["schemas"]["BulkChange"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["BulkDone"];
                };
            };
            /** @description Any failure */
            default: {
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
                "application/json": components["schemas"]["BulkChange"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["BulkDone"];
                };
            };
            /** @description Any failure */
            default: {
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
                    "application/json": string[];
                };
            };
            /** @description Any failure */
            default: {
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
            query?: {
                archived_only?: boolean;
                collection?: string | null;
                colour_name?: string | null;
                creator?: string | null;
                favourites_only?: boolean;
                fit?: components["schemas"]["FitResult"] | null;
                include_archived?: boolean;
                last_outcome?: components["schemas"]["PrintOutcome"] | null;
                material?: string | null;
                max_size_mm?: number | string | null;
                min_size_mm?: number | string | null;
                printer_name?: string | null;
                recent_only?: boolean;
                sort?: components["schemas"]["LibrarySort"] | null;
                tag?: string[] | null;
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
                    "application/json": components["schemas"]["Facets"];
                };
            };
            /** @description Any failure */
            default: {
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
    library_get_preview: {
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
                collection?: string | null;
                colour_name?: string | null;
                creator?: string | null;
                favourites_only?: boolean;
                fit?: components["schemas"]["FitResult"] | null;
                include_archived?: boolean;
                last_outcome?: components["schemas"]["PrintOutcome"] | null;
                limit?: number;
                material?: string | null;
                max_size_mm?: number | string | null;
                min_size_mm?: number | string | null;
                offset?: number;
                printer_name?: string | null;
                recent_only?: boolean;
                sort?: components["schemas"]["LibrarySort"] | null;
                tag?: string[] | null;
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
                    "application/json": components["schemas"]["Page_ModelSummary_"];
                };
            };
            /** @description Any failure */
            default: {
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
            header?: never;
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
    library_set_archived: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                model_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ArchivedState"];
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
    library_set_favourite: {
        parameters: {
            query?: never;
            header?: never;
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
            header?: never;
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
    library_add_source: {
        parameters: {
            query?: never;
            header?: never;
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
            header?: never;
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
            header?: never;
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
            header?: never;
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
    library_update_part: {
        parameters: {
            query?: never;
            header?: never;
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
            header?: never;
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
    library_update_revision: {
        parameters: {
            query?: never;
            header?: never;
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
            header?: never;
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
    library_update_source: {
        parameters: {
            query?: never;
            header?: never;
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
            header?: never;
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
    library_decide_tag: {
        parameters: {
            query?: never;
            header?: never;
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
    printer_list_match_candidates: {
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
                    "application/json": components["schemas"]["MatchCandidateView"][];
                };
            };
            /** @description Any failure */
            default: {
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
    printer_edit_attempt_contents: {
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
    printer_match_attempt: {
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
            header?: never;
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
            header?: never;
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
    printer_accept_estimates: {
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
    printer_list_attempts_to_confirm: {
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
    printer_set_monitoring: {
        parameters: {
            query?: never;
            header?: never;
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
    printer_add_attempt_photo: {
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
