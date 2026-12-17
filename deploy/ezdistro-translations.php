<?php
/**
 * Plugin Name: EzDistro translations
 * Description: Closes the one REST gap in free Polylang: creating a translation group.
 * Version: 1.0.0
 *
 * Install as wp-content/mu-plugins/ezdistro-translations.php. Authentication is
 * the same WordPress application password the publisher already uses; the
 * capability check is the normal edit_post check.
 */

add_action('rest_api_init', function () {
    register_rest_route('ezdistro/v1', '/translations', [
        'methods'  => 'POST',
        'permission_callback' => function () {
            return current_user_can('edit_posts');
        },
        'args' => [
            'post_id' => ['required' => true, 'type' => 'integer'],
            'lang' => ['required' => true, 'type' => 'string'],
            'translation_of' => ['required' => true, 'type' => 'integer'],
        ],
        'callback' => function (WP_REST_Request $request) {
            if (!function_exists('pll_save_post_translations')) {
                return new WP_Error('polylang_missing', 'Polylang is not active.', ['status' => 501]);
            }
            $post_id = (int) $request['post_id'];
            $source = (int) $request['translation_of'];
            if (!current_user_can('edit_post', $post_id) || !current_user_can('edit_post', $source)) {
                return new WP_Error('forbidden', 'Not allowed to edit these posts.', ['status' => 403]);
            }
            $language = preg_replace('/[^A-Za-z0-9_-]/', '', (string) $request['lang']);
            $source_lang = pll_get_post_language($source);
            $group = pll_get_post_translations($source);
            if (!is_array($group) || !$group) {
                $group = $source_lang ? [$source_lang => $source] : [];
            }
            $group[$language] = $post_id;
            pll_save_post_translations($group);
            return ['post_id' => $post_id, 'lang' => $language, 'translations' => $group];
        },
    ]);
});
