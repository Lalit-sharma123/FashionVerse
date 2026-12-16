# FashionVerse database ER diagrams

Generated from the SQLAlchemy models by `python -m scripts.gen_erd` — do not edit by hand.

154 tables across 25 domains. Relationships to tables in other domains are listed under each diagram.

## ads

```mermaid
erDiagram
    ad_campaigns {
        bigint brand_id FK
        bigint created_by_id FK
        varchar name
        varchar objective
        varchar placement
        bigint budget_paise
        bigint daily_budget_paise
        bigint cpm_paise
        jsonb targeting
        datetime starts_at
        datetime ends_at
        varchar status
        bigint funded_payment_id FK
        text review_note
        bigint reviewed_by_id FK
        datetime reviewed_at
        bigint spent_paise
        datetime completed_at
        bigint id PK
        datetime created_at
        datetime updated_at
        datetime deleted_at
    }
    ad_creatives {
        bigint ad_campaign_id FK
        bigint post_id FK
        bigint product_id FK
        varchar headline
        varchar cta_url
        varchar status
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    ad_campaigns ||--o{ ad_creatives : "ad_campaign_id"
    ad_clicks {
        bigint creative_id FK
        bigint campaign_id FK
        bigint user_id FK
        varchar viewer_key
        date day
        boolean billable
        datetime created_at
        bigint id PK
    }
    ad_campaigns ||--o{ ad_clicks : "campaign_id"
    ad_creatives ||--o{ ad_clicks : "creative_id"
    ad_impressions {
        bigint creative_id FK
        bigint campaign_id FK
        bigint user_id FK
        varchar viewer_key
        date day
        boolean billable
        datetime created_at
        bigint id PK
    }
    ad_creatives ||--o{ ad_impressions : "creative_id"
    ad_campaigns ||--o{ ad_impressions : "campaign_id"
```

External references: `ad_campaigns.brand_id` → `brand_profiles`, `ad_campaigns.created_by_id` → `users`, `ad_campaigns.funded_payment_id` → `payments`, `ad_campaigns.reviewed_by_id` → `users`, `ad_clicks.user_id` → `users`, `ad_creatives.post_id` → `posts`, `ad_creatives.product_id` → `products`, `ad_impressions.user_id` → `users`

## affiliates

```mermaid
erDiagram
    commission_rules {
        varchar scope
        bigint scope_id
        bigint creator_id FK
        integer creator_share_bps
        integer priority
        datetime active_from
        datetime active_until
        boolean is_active
        varchar note
        bigint created_by_id FK
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    affiliate_programs {
        bigint merchant_id FK
        bigint brand_id FK
        varchar name
        integer commission_bps
        integer cookie_days
        varchar status
        text terms
        datetime starts_at
        datetime ends_at
        bigint created_by_id FK
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    affiliate_settlements {
        bigint merchant_id FK
        bigint amount_paise
        varchar currency
        varchar reference
        datetime period_start
        datetime period_end
        text note
        bigint recorded_by_id FK
        datetime created_at
        bigint id PK
    }
    affiliate_links {
        bigint creator_id FK
        bigint product_id FK
        bigint program_id FK
        bigint campaign_id FK
        bigint post_id FK
        varchar code
        bigint clicks_count
        integer conversions_count
        boolean is_active
        datetime created_at
        datetime deactivated_at
        bigint id PK
    }
    affiliate_programs |o--o{ affiliate_links : "program_id"
    affiliate_conversions {
        bigint merchant_id FK
        varchar merchant_order_id
        bigint link_id FK
        bigint click_id FK
        bigint creator_id FK
        bigint product_id FK
        bigint program_id FK
        bigint campaign_id FK
        bigint order_amount_paise
        bigint commission_paise
        varchar currency
        varchar order_status
        varchar status
        datetime ordered_at
        datetime eligible_at
        datetime approved_at
        datetime reversed_at
        jsonb raw
        varchar source
        boolean held_for_review
        varchar review_reason
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    affiliate_programs |o--o{ affiliate_conversions : "program_id"
    affiliate_links |o--o{ affiliate_conversions : "link_id"
    affiliate_commissions {
        bigint conversion_id FK
        bigint creator_id FK
        bigint rule_id FK
        integer creator_share_bps
        bigint creator_amount_paise
        bigint platform_amount_paise
        varchar status
        varchar ledger_txn_key
        varchar reversal_txn_key
        datetime created_at
        datetime approved_at
        datetime reversed_at
        bigint id PK
    }
    affiliate_conversions ||--o{ affiliate_commissions : "conversion_id"
    commission_rules |o--o{ affiliate_commissions : "rule_id"
```

External references: `affiliate_commissions.creator_id` → `users`, `affiliate_conversions.campaign_id` → `campaigns`, `affiliate_conversions.click_id` → `product_clicks`, `affiliate_conversions.creator_id` → `users`, `affiliate_conversions.merchant_id` → `merchants`, `affiliate_conversions.product_id` → `products`, `affiliate_links.campaign_id` → `campaigns`, `affiliate_links.creator_id` → `users`, `affiliate_links.post_id` → `posts`, `affiliate_links.product_id` → `products`, `affiliate_programs.brand_id` → `brand_profiles`, `affiliate_programs.created_by_id` → `users`, `affiliate_programs.merchant_id` → `merchants`, `affiliate_settlements.merchant_id` → `merchants`, `affiliate_settlements.recorded_by_id` → `users`, `commission_rules.created_by_id` → `users`, `commission_rules.creator_id` → `users`

## ai

```mermaid
erDiagram
    image_embeddings {
        varchar entity_type
        bigint entity_id
        bigint owner_id
        varchar image_url
        varchar model
        integer dims
        array vector
        varchar category
        array colors
        bigint price_paise
        bigint brand_id
        datetime created_at
        bigint id PK
    }
    ai_chat_sessions {
        bigint user_id FK
        varchar title
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    ai_generated_outfits {
        bigint user_id FK
        jsonb request
        jsonb result
        boolean saved
        datetime created_at
        bigint id PK
    }
    ai_requests {
        bigint user_id FK
        varchar operation
        varchar model
        varchar provider
        boolean fallback_used
        varchar input_hash
        integer latency_ms
        integer credits_charged
        varchar charged_via
        varchar status
        text error
        datetime created_at
        bigint id PK
    }
    ai_style_profiles {
        bigint user_id PK,FK
        jsonb summary
        datetime computed_at
    }
    try_on_jobs {
        bigint user_id FK
        varchar person_image_key
        varchar garment_source
        bigint garment_ref_id
        varchar garment_image_url
        varchar garment_image_key
        varchar status
        varchar result_url
        varchar result_key
        text error
        datetime consent_given_at
        datetime expires_at
        boolean is_shared
        varchar charged_via
        integer credits_charged
        varchar usage_period
        boolean refunded
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    ai_chat_messages {
        bigint session_id FK
        varchar role
        text content
        jsonb meta
        datetime created_at
        bigint id PK
    }
    ai_chat_sessions ||--o{ ai_chat_messages : "session_id"
```

External references: `ai_chat_sessions.user_id` → `users`, `ai_generated_outfits.user_id` → `users`, `ai_requests.user_id` → `users`, `ai_style_profiles.user_id` → `users`, `try_on_jobs.user_id` → `users`

## analytics

```mermaid
erDiagram
    platform_daily_metrics {
        date day PK
        varchar metric PK
        varchar dimension PK
        bigint value
        datetime updated_at
    }
```

## billing

```mermaid
erDiagram
    invoice_counters {
        varchar fy PK
        bigint last_number
    }
    enterprise_inquiries {
        bigint user_id FK
        varchar company_name
        varchar contact_name
        varchar email
        varchar phone
        varchar website
        varchar company_size
        text needs
        varchar budget_range
        varchar status
        bigint handled_by_id FK
        text notes
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    invoices {
        varchar number
        bigint user_id FK
        bigint brand_id FK
        bigint payment_id FK
        varchar kind
        jsonb bill_to
        jsonb seller
        jsonb line_items
        bigint subtotal_paise
        bigint tax_paise
        integer tax_bps
        bigint total_paise
        bigint refunded_paise
        varchar currency
        datetime issued_at
        varchar status
        bigint id PK
        datetime created_at
        datetime updated_at
    }
```

External references: `enterprise_inquiries.handled_by_id` → `users`, `enterprise_inquiries.user_id` → `users`, `invoices.brand_id` → `brand_profiles`, `invoices.payment_id` → `payments`, `invoices.user_id` → `users`

## business

```mermaid
erDiagram
    agency_profiles {
        bigint owner_user_id FK
        varchar name
        text description
        varchar website
        varchar logo_url
        boolean is_verified
        bigint id PK
        datetime created_at
        datetime updated_at
        datetime deleted_at
    }
    brand_profiles {
        bigint owner_user_id FK
        varchar name
        varchar slug
        text description
        varchar logo_url
        varchar cover_url
        varchar website
        varchar contact_email
        varchar contact_phone
        array categories
        varchar city
        varchar country
        varchar legal_name
        varchar gstin
        boolean is_verified
        datetime verified_at
        integer followers_count
        bigint id PK
        datetime created_at
        datetime updated_at
        datetime deleted_at
    }
    creator_profiles {
        bigint user_id PK,FK
        varchar category
        array niches
        varchar headline
        varchar city
        varchar country
        varchar contact_email
        varchar contact_preference
        boolean available_for_collaborations
        bigint min_budget_paise
        boolean is_verified
        datetime verified_at
        integer engagement_rate_bps
        numeric avg_campaign_rating
        integer completed_collaborations
        integer quality_score
        datetime created_at
        datetime updated_at
    }
    agency_clients {
        bigint agency_id FK
        bigint brand_id FK
        varchar status
        bigint budget_cap_paise
        bigint approved_by_id FK
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    brand_profiles ||--o{ agency_clients : "brand_id"
    agency_profiles ||--o{ agency_clients : "agency_id"
    agency_members {
        bigint agency_id PK,FK
        bigint user_id PK,FK
        varchar role
        datetime created_at
    }
    agency_profiles ||--o{ agency_members : "agency_id"
    brand_follows {
        bigint brand_id PK,FK
        bigint user_id PK,FK
        datetime created_at
    }
    brand_profiles ||--o{ brand_follows : "brand_id"
    brand_members {
        bigint brand_id PK,FK
        bigint user_id PK,FK
        varchar role
        datetime created_at
    }
    brand_profiles ||--o{ brand_members : "brand_id"
```

External references: `agency_clients.approved_by_id` → `users`, `agency_members.user_id` → `users`, `agency_profiles.owner_user_id` → `users`, `brand_follows.user_id` → `users`, `brand_members.user_id` → `users`, `brand_profiles.owner_user_id` → `users`, `creator_profiles.user_id` → `users`

## challenges

```mermaid
erDiagram
    badges {
        varchar code
        varchar name
        text description
        varchar icon
        varchar category
        jsonb criteria
        boolean is_active
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    user_badges {
        bigint user_id PK,FK
        bigint badge_id PK,FK
        datetime awarded_at
    }
    badges ||--o{ user_badges : "badge_id"
    fashion_challenges {
        varchar title
        text description
        varchar theme
        varchar cadence
        bigint community_id FK
        bigint sponsor_brand_id FK
        text prize_description
        varchar cover_url
        datetime starts_at
        datetime ends_at
        datetime voting_ends_at
        varchar status
        integer entries_count
        bigint created_by FK
        datetime closed_at
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    challenge_entries {
        bigint challenge_id FK
        bigint user_id FK
        bigint post_id FK
        bigint outfit_id FK
        varchar image_url
        text caption
        integer votes_count
        integer rank
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    fashion_challenges ||--o{ challenge_entries : "challenge_id"
    fashion_battles {
        bigint challenger_id FK
        bigint opponent_id FK
        bigint entry_a_post_id FK
        bigint entry_a_outfit_id FK
        varchar entry_a_image_url
        bigint entry_b_post_id FK
        bigint entry_b_outfit_id FK
        varchar entry_b_image_url
        varchar theme
        varchar status
        integer duration_hours
        datetime starts_at
        datetime ends_at
        integer votes_a
        integer votes_b
        bigint winner_id FK
        bigint community_id FK
        datetime closed_at
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    battle_votes {
        bigint battle_id PK,FK
        bigint user_id PK,FK
        varchar side
        boolean counted
        datetime created_at
    }
    fashion_battles ||--o{ battle_votes : "battle_id"
    challenge_votes {
        bigint entry_id PK,FK
        bigint user_id PK,FK
        bigint challenge_id FK
        boolean counted
        datetime created_at
    }
    challenge_entries ||--o{ challenge_votes : "entry_id"
    fashion_challenges ||--o{ challenge_votes : "challenge_id"
```

External references: `battle_votes.user_id` → `users`, `challenge_entries.outfit_id` → `outfits`, `challenge_entries.post_id` → `posts`, `challenge_entries.user_id` → `users`, `challenge_votes.user_id` → `users`, `fashion_battles.challenger_id` → `users`, `fashion_battles.community_id` → `communities`, `fashion_battles.entry_a_outfit_id` → `outfits`, `fashion_battles.entry_a_post_id` → `posts`, `fashion_battles.entry_b_outfit_id` → `outfits`, `fashion_battles.entry_b_post_id` → `posts`, `fashion_battles.opponent_id` → `users`, `fashion_battles.winner_id` → `users`, `fashion_challenges.community_id` → `communities`, `fashion_challenges.created_by` → `users`, `fashion_challenges.sponsor_brand_id` → `brand_profiles`, `user_badges.user_id` → `users`

## commerce

```mermaid
erDiagram
    merchants {
        varchar name
        varchar slug
        varchar website
        varchar logo_url
        varchar affiliate_network
        integer default_commission_bps
        integer cookie_days
        text postback_secret_encrypted
        boolean is_active
        bigint brand_id FK
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    product_collections {
        bigint brand_id FK
        varchar name
        varchar slug
        text description
        varchar cover_url
        boolean is_published
        datetime published_at
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    products {
        bigint brand_id FK
        bigint merchant_id FK
        varchar name
        varchar slug
        text description
        varchar category
        varchar subcategory
        varchar gender
        bigint price_paise
        bigint compare_at_price_paise
        varchar currency
        array colors
        array sizes
        array materials
        array tags
        array image_urls
        array video_urls
        varchar product_url
        varchar availability
        numeric rating_avg
        integer rating_count
        bigint click_count
        integer wishlist_count
        boolean is_active
        bigint created_by_id FK
        tsvector search_vector
        bigint id PK
        datetime created_at
        datetime updated_at
        datetime deleted_at
    }
    merchants |o--o{ products : "merchant_id"
    product_collection_items {
        bigint collection_id PK,FK
        bigint product_id PK,FK
        integer position
        datetime created_at
    }
    products ||--o{ product_collection_items : "product_id"
    product_collections ||--o{ product_collection_items : "collection_id"
    product_reviews {
        bigint product_id FK
        bigint user_id FK
        smallint rating
        varchar title
        text body
        varchar fit_feedback
        boolean is_verified_purchase
        integer helpful_count
        varchar hidden_reason
        array moderation_flags
        bigint id PK
        datetime created_at
        datetime updated_at
        datetime deleted_at
    }
    products ||--o{ product_reviews : "product_id"
    product_variants {
        bigint product_id FK
        varchar sku
        varchar color
        varchar size
        bigint price_paise
        integer stock_quantity
        varchar availability
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    products ||--o{ product_variants : "product_id"
    wishlists {
        bigint user_id PK,FK
        bigint product_id PK,FK
        datetime created_at
    }
    products ||--o{ wishlists : "product_id"
    product_clicks {
        bigint product_id FK
        bigint user_id FK
        bigint affiliate_link_id FK
        varchar visitor_hash
        varchar ip_hash
        varchar source
        bigint source_id
        boolean is_suspected_fraud
        varchar fraud_reason
        boolean is_unique
        datetime created_at
        bigint id PK
    }
    products ||--o{ product_clicks : "product_id"
    product_review_votes {
        bigint review_id PK,FK
        bigint user_id PK,FK
        datetime created_at
    }
    product_reviews ||--o{ product_review_votes : "review_id"
```

External references: `merchants.brand_id` → `brand_profiles`, `product_clicks.affiliate_link_id` → `affiliate_links`, `product_clicks.user_id` → `users`, `product_collections.brand_id` → `brand_profiles`, `product_review_votes.user_id` → `users`, `product_reviews.user_id` → `users`, `products.brand_id` → `brand_profiles`, `products.created_by_id` → `users`, `wishlists.user_id` → `users`

## communities

```mermaid
erDiagram
    communities {
        varchar slug
        varchar name
        text description
        varchar category
        varchar cover_url
        varchar visibility
        bigint owner_id FK
        integer members_count
        integer posts_count
        text rules_text
        bigint id PK
        datetime created_at
        datetime updated_at
        datetime deleted_at
    }
    community_events {
        bigint community_id FK
        varchar title
        text description
        datetime starts_at
        datetime ends_at
        varchar location
        varchar online_url
        bigint created_by FK
        datetime cancelled_at
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    communities ||--o{ community_events : "community_id"
    community_join_requests {
        bigint community_id FK
        bigint user_id FK
        varchar status
        varchar message
        bigint decided_by_id FK
        datetime decided_at
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    communities ||--o{ community_join_requests : "community_id"
    community_members {
        bigint community_id PK,FK
        bigint user_id PK,FK
        varchar role
        varchar status
        text banned_reason
        datetime joined_at
    }
    communities ||--o{ community_members : "community_id"
    community_rules {
        bigint community_id FK
        integer position
        varchar title
        text body
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    communities ||--o{ community_rules : "community_id"
    community_event_rsvps {
        bigint event_id PK,FK
        bigint user_id PK,FK
        varchar status
        datetime created_at
    }
    community_events ||--o{ community_event_rsvps : "event_id"
    community_threads {
        bigint community_id FK
        bigint author_id FK
        varchar thread_type
        varchar title
        text body
        array image_urls
        varchar option_a_image_url
        varchar option_b_image_url
        bigint post_id FK
        integer comment_count
        integer vote_count
        integer rating_sum
        integer rating_count
        boolean pinned
        boolean locked
        text hidden_reason
        bigint id PK
        datetime created_at
        datetime updated_at
        datetime deleted_at
    }
    communities ||--o{ community_threads : "community_id"
    community_comments {
        bigint thread_id FK
        bigint author_id FK
        bigint parent_id FK
        text body
        text hidden_reason
        bigint id PK
        datetime created_at
        datetime updated_at
        datetime deleted_at
    }
    community_threads ||--o{ community_comments : "thread_id"
    community_polls {
        bigint thread_id PK,FK
        datetime closes_at
        boolean multi_choice
        integer voters_count
    }
    community_threads ||--o{ community_polls : "thread_id"
    community_thread_ratings {
        bigint thread_id PK,FK
        bigint user_id PK,FK
        smallint rating
        datetime created_at
    }
    community_threads ||--o{ community_thread_ratings : "thread_id"
    community_poll_options {
        bigint thread_id FK
        varchar label
        varchar color_hex
        smallint position
        integer votes_count
        bigint id PK
    }
    community_polls ||--o{ community_poll_options : "thread_id"
    community_poll_votes {
        bigint thread_id FK
        bigint option_id PK,FK
        bigint user_id PK,FK
        datetime created_at
    }
    community_poll_options ||--o{ community_poll_votes : "option_id"
    community_polls ||--o{ community_poll_votes : "thread_id"
```

External references: `communities.owner_id` → `users`, `community_comments.author_id` → `users`, `community_event_rsvps.user_id` → `users`, `community_events.created_by` → `users`, `community_join_requests.decided_by_id` → `users`, `community_join_requests.user_id` → `users`, `community_members.user_id` → `users`, `community_poll_votes.user_id` → `users`, `community_thread_ratings.user_id` → `users`, `community_threads.author_id` → `users`, `community_threads.post_id` → `posts`

## follows

```mermaid
erDiagram
    follows {
        bigint follower_id PK,FK
        bigint followee_id PK,FK
        varchar status
        datetime created_at
    }
```

External references: `follows.followee_id` → `users`, `follows.follower_id` → `users`

## gamification

```mermaid
erDiagram
    points_events {
        bigint user_id FK
        varchar action
        integer points
        bigint community_id FK
        datetime created_at
        bigint id PK
    }
```

External references: `points_events.community_id` → `communities`, `points_events.user_id` → `users`

## identity

```mermaid
erDiagram
    permissions {
        varchar code
        varchar description
        bigint id PK
    }
    roles {
        varchar name
        varchar description
        boolean is_system
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    users {
        varchar email
        datetime email_verified_at
        varchar phone
        datetime phone_verified_at
        varchar username
        varchar password_hash
        varchar account_type
        varchar status
        text status_reason
        datetime suspended_until
        boolean is_verified
        integer token_version
        boolean two_factor_enabled
        text totp_secret_encrypted
        datetime last_login_at
        datetime last_active_at
        datetime deletion_requested_at
        integer points
        integer level
        integer streak_days
        date last_streak_date
        bigint id PK
        datetime created_at
        datetime updated_at
        datetime deleted_at
    }
    blocked_users {
        bigint blocker_id PK,FK
        bigint blocked_id PK,FK
        datetime created_at
    }
    users ||--o{ blocked_users : "blocker_id"
    users ||--o{ blocked_users : "blocked_id"
    login_history {
        bigint user_id FK
        varchar identifier
        varchar method
        boolean success
        varchar failure_reason
        inet ip_address
        varchar user_agent
        boolean is_suspicious
        datetime created_at
        bigint id PK
    }
    users |o--o{ login_history : "user_id"
    muted_users {
        bigint muter_id PK,FK
        bigint muted_id PK,FK
        datetime created_at
    }
    users ||--o{ muted_users : "muted_id"
    users ||--o{ muted_users : "muter_id"
    oauth_accounts {
        bigint user_id FK
        varchar provider
        varchar provider_user_id
        varchar email
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    users ||--o{ oauth_accounts : "user_id"
    role_permissions {
        bigint role_id PK,FK
        bigint permission_id PK,FK
    }
    permissions ||--o{ role_permissions : "permission_id"
    roles ||--o{ role_permissions : "role_id"
    user_preferences {
        bigint user_id PK,FK
        array fashion_interests
        array categories
        array favorite_brands
        array preferred_colors
        array style_preferences
        datetime onboarding_completed_at
        datetime created_at
        datetime updated_at
    }
    users ||--o{ user_preferences : "user_id"
    user_privacy_settings {
        bigint user_id PK,FK
        boolean is_private
        boolean show_activity_status
        varchar allow_messages_from
        boolean allow_tagging
        boolean allow_mentions
        boolean personalized_recommendations
        boolean search_history_consent
        boolean marketing_emails
        datetime created_at
        datetime updated_at
    }
    users ||--o{ user_privacy_settings : "user_id"
    user_profiles {
        bigint user_id PK,FK
        varchar display_name
        varchar bio
        varchar avatar_url
        varchar cover_url
        varchar website
        varchar gender
        varchar city
        varchar region
        varchar country
        integer followers_count
        integer following_count
        integer posts_count
        bigint profile_views
        datetime created_at
        datetime updated_at
    }
    users ||--o{ user_profiles : "user_id"
    user_roles {
        bigint user_id PK,FK
        bigint role_id PK,FK
        bigint granted_by_id FK
        datetime created_at
    }
    users |o--o{ user_roles : "granted_by_id"
    roles ||--o{ user_roles : "role_id"
    users ||--o{ user_roles : "user_id"
    user_sessions {
        bigint user_id FK
        varchar device_name
        varchar user_agent
        inet ip_address
        datetime created_at
        datetime last_seen_at
        datetime revoked_at
        varchar revoke_reason
        boolean two_factor_passed
        bigint id PK
    }
    users ||--o{ user_sessions : "user_id"
    user_verifications {
        bigint user_id FK
        varchar purpose
        varchar target
        varchar code_hash
        integer attempts
        datetime expires_at
        datetime consumed_at
        datetime created_at
        bigint id PK
    }
    users |o--o{ user_verifications : "user_id"
    verification_applications {
        bigint user_id FK
        varchar kind
        varchar status
        jsonb details
        array document_urls
        bigint reviewed_by_id FK
        datetime reviewed_at
        text review_notes
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    users ||--o{ verification_applications : "user_id"
    users |o--o{ verification_applications : "reviewed_by_id"
    refresh_tokens {
        bigint session_id FK
        bigint user_id FK
        varchar token_hash
        datetime expires_at
        datetime rotated_at
        datetime revoked_at
        datetime created_at
        bigint id PK
    }
    users ||--o{ refresh_tokens : "user_id"
    user_sessions ||--o{ refresh_tokens : "session_id"
```

## ledger

```mermaid
erDiagram
    ledger_accounts {
        bigint owner_user_id FK
        varchar code
        varchar currency
        varchar normal_balance
        datetime created_at
        bigint id PK
    }
    ledger_transactions {
        varchar kind
        varchar idempotency_key
        varchar reference_type
        varchar reference_id
        varchar description
        jsonb metadata
        bigint created_by_id FK
        datetime created_at
        bigint id PK
    }
    ledger_entries {
        bigint transaction_id FK
        bigint account_id FK
        varchar direction
        bigint amount_paise
        datetime created_at
        bigint id PK
    }
    ledger_transactions ||--o{ ledger_entries : "transaction_id"
    ledger_accounts ||--o{ ledger_entries : "account_id"
```

External references: `ledger_accounts.owner_user_id` → `users`, `ledger_transactions.created_by_id` → `users`

## marketplace

```mermaid
erDiagram
    creator_media_kits {
        bigint creator_id FK
        varchar share_token
        jsonb snapshot
        datetime generated_at
        bigint id PK
    }
    creator_rates {
        bigint creator_id FK
        varchar deliverable_type
        bigint price_paise
        text description
        boolean is_public
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    campaigns {
        bigint brand_id FK
        bigint agency_id FK
        bigint created_by_id FK
        varchar title
        text description
        varchar objective
        varchar category
        jsonb target_audience
        varchar location
        bigint budget_paise
        integer service_fee_bps
        integer min_followers
        integer max_followers
        integer min_engagement_bps
        jsonb deliverables
        date start_date
        date end_date
        date application_deadline
        text terms
        varchar visibility
        varchar status
        datetime published_at
        datetime closed_at
        datetime cancelled_at
        bigint id PK
        datetime created_at
        datetime updated_at
        datetime deleted_at
    }
    campaign_applications {
        bigint campaign_id FK
        bigint creator_id FK
        text pitch
        bigint proposed_fee_paise
        varchar status
        bigint reviewed_by_id FK
        datetime reviewed_at
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    campaigns ||--o{ campaign_applications : "campaign_id"
    campaign_invitations {
        bigint campaign_id FK
        bigint creator_id FK
        bigint invited_by_id FK
        text message
        bigint offered_fee_paise
        varchar status
        datetime expires_at
        datetime responded_at
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    campaigns ||--o{ campaign_invitations : "campaign_id"
    creator_portfolio_items {
        bigint creator_id FK
        varchar title
        text description
        varchar media_url
        bigint post_id FK
        varchar brand_name
        integer position
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    campaign_products {
        bigint campaign_id PK,FK
        bigint product_id PK,FK
    }
    campaigns ||--o{ campaign_products : "campaign_id"
    collaborations {
        bigint campaign_id FK
        bigint brand_id FK
        bigint creator_id FK
        bigint application_id FK
        bigint invitation_id FK
        bigint agreed_fee_paise
        bigint brand_fee_paise
        bigint creator_fee_paise
        varchar status
        varchar status_before_dispute
        bigint funded_payment_id FK
        bigint escrow_owner_id FK
        datetime funded_at
        datetime completed_at
        datetime cancelled_at
        bigint cancelled_by_id FK
        text cancel_reason
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    campaign_invitations |o--o{ collaborations : "invitation_id"
    campaign_applications |o--o{ collaborations : "application_id"
    campaigns ||--o{ collaborations : "campaign_id"
    collaboration_deliverables {
        bigint collaboration_id FK
        varchar type
        text description
        date due_date
        varchar status
        bigint post_id FK
        array content_urls
        text submission_note
        datetime submitted_at
        bigint reviewed_by_id FK
        datetime reviewed_at
        text feedback
        integer revision_count
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    collaborations ||--o{ collaboration_deliverables : "collaboration_id"
    collaboration_offers {
        bigint collaboration_id FK
        bigint proposed_by_id FK
        varchar side
        bigint fee_paise
        text terms
        jsonb deliverables
        varchar status
        bigint responded_by_id FK
        datetime responded_at
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    collaborations ||--o{ collaboration_offers : "collaboration_id"
    collaboration_reviews {
        bigint collaboration_id FK
        bigint reviewer_id FK
        bigint reviewee_id FK
        varchar reviewer_side
        smallint rating
        text comment
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    collaborations ||--o{ collaboration_reviews : "collaboration_id"
    collaboration_contracts {
        bigint collaboration_id FK
        bigint offer_id FK
        integer version
        text terms_text
        jsonb deliverables
        bigint fee_paise
        datetime brand_accepted_at
        bigint brand_accepted_by_id FK
        datetime creator_accepted_at
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    collaboration_offers |o--o{ collaboration_contracts : "offer_id"
    collaborations ||--o{ collaboration_contracts : "collaboration_id"
```

External references: `campaign_applications.creator_id` → `users`, `campaign_applications.reviewed_by_id` → `users`, `campaign_invitations.creator_id` → `users`, `campaign_invitations.invited_by_id` → `users`, `campaign_products.product_id` → `products`, `campaigns.agency_id` → `agency_profiles`, `campaigns.brand_id` → `brand_profiles`, `campaigns.created_by_id` → `users`, `collaboration_contracts.brand_accepted_by_id` → `users`, `collaboration_deliverables.post_id` → `posts`, `collaboration_deliverables.reviewed_by_id` → `users`, `collaboration_offers.proposed_by_id` → `users`, `collaboration_offers.responded_by_id` → `users`, `collaboration_reviews.reviewee_id` → `users`, `collaboration_reviews.reviewer_id` → `users`, `collaborations.brand_id` → `brand_profiles`, `collaborations.cancelled_by_id` → `users`, `collaborations.creator_id` → `users`, `collaborations.escrow_owner_id` → `users`, `collaborations.funded_payment_id` → `payments`, `creator_media_kits.creator_id` → `users`, `creator_portfolio_items.creator_id` → `users`, `creator_portfolio_items.post_id` → `posts`, `creator_rates.creator_id` → `users`

## messaging

```mermaid
erDiagram
    conversations {
        varchar kind
        varchar title
        bigint created_by_id FK
        varchar direct_key
        bigint collaboration_id FK
        datetime last_message_at
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    conversation_members {
        bigint conversation_id PK,FK
        bigint user_id PK,FK
        varchar role
        varchar state
        varchar request_status
        bigint last_read_message_id
        boolean muted
        datetime joined_at
        datetime left_at
    }
    conversations ||--o{ conversation_members : "conversation_id"
    messages {
        bigint conversation_id FK
        bigint sender_id FK
        varchar kind
        text body
        bigint ref_id
        varchar moderation_status
        datetime edited_at
        datetime deleted_at
        datetime created_at
        tsvector search_vector
        bigint id PK
    }
    conversations ||--o{ messages : "conversation_id"
    message_attachments {
        bigint message_id FK
        varchar url
        varchar key
        varchar media_type
        integer width
        integer height
        datetime created_at
        bigint id PK
    }
    messages ||--o{ message_attachments : "message_id"
```

External references: `conversation_members.user_id` → `users`, `conversations.collaboration_id` → `collaborations`, `conversations.created_by_id` → `users`, `messages.sender_id` → `users`

## moderation

```mermaid
erDiagram
    disputes {
        varchar subject_type
        bigint subject_id
        bigint opened_by_id FK
        bigint against_user_id FK
        varchar reason
        text description
        varchar status
        varchar resolution
        bigint resolution_amount_paise
        text resolution_note
        bigint resolved_by_id FK
        datetime resolved_at
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    reports {
        bigint reporter_id FK
        varchar target_type
        bigint target_id
        bigint target_owner_id FK
        varchar reason
        text details
        array evidence_urls
        varchar status
        bigint assigned_to_id FK
        bigint resolved_by_id FK
        datetime resolved_at
        text resolution_note
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    support_tickets {
        bigint user_id FK
        varchar subject
        varchar category
        varchar status
        varchar priority
        bigint assigned_to_id FK
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    dispute_messages {
        bigint dispute_id FK
        bigint author_id FK
        text body
        array attachment_urls
        datetime created_at
        bigint id PK
    }
    disputes ||--o{ dispute_messages : "dispute_id"
    moderation_actions {
        bigint moderator_id FK
        varchar target_type
        bigint target_id
        varchar action
        text reason
        bigint report_id FK
        datetime expires_at
        datetime created_at
        bigint id PK
    }
    reports |o--o{ moderation_actions : "report_id"
    support_ticket_messages {
        bigint ticket_id FK
        bigint author_id FK
        text body
        boolean is_internal
        datetime created_at
        bigint id PK
    }
    support_tickets ||--o{ support_ticket_messages : "ticket_id"
```

External references: `dispute_messages.author_id` → `users`, `disputes.against_user_id` → `users`, `disputes.opened_by_id` → `users`, `disputes.resolved_by_id` → `users`, `moderation_actions.moderator_id` → `users`, `reports.assigned_to_id` → `users`, `reports.reporter_id` → `users`, `reports.resolved_by_id` → `users`, `reports.target_owner_id` → `users`, `support_ticket_messages.author_id` → `users`, `support_tickets.assigned_to_id` → `users`, `support_tickets.user_id` → `users`

## notifications

```mermaid
erDiagram
    notification_preferences {
        bigint user_id PK,FK
        varchar type PK
        boolean in_app
        boolean email
        boolean push
    }
    notifications {
        bigint user_id FK
        bigint actor_id FK
        varchar type
        varchar title
        text body
        jsonb data
        datetime read_at
        datetime created_at
        bigint id PK
    }
    push_devices {
        bigint user_id FK
        varchar token
        varchar platform
        bigint id PK
        datetime created_at
        datetime updated_at
    }
```

External references: `notification_preferences.user_id` → `users`, `notifications.actor_id` → `users`, `notifications.user_id` → `users`, `push_devices.user_id` → `users`

## outfits

```mermaid
erDiagram
    outfit_collections {
        bigint owner_id FK
        varchar name
        text description
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    outfits {
        bigint owner_id FK
        varchar title
        text description
        varchar occasion
        varchar season
        array style_tags
        jsonb canvas
        varchar cover_url
        varchar cover_key
        varchar status
        varchar visibility
        datetime scheduled_at
        datetime published_at
        bigint published_post_id FK
        varchar source
        bigint id PK
        datetime created_at
        datetime updated_at
        datetime deleted_at
    }
    planner_trips {
        bigint user_id FK
        varchar name
        varchar destination
        date start_date
        date end_date
        varchar trip_type
        text notes
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    outfit_calendar {
        bigint user_id FK
        date date
        bigint outfit_id FK
        varchar occasion
        varchar event_name
        text notes
        datetime reminder_at
        datetime reminded_at
        varchar status
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    outfits |o--o{ outfit_calendar : "outfit_id"
    outfit_collection_items {
        bigint collection_id PK,FK
        bigint outfit_id PK,FK
        datetime added_at
    }
    outfits ||--o{ outfit_collection_items : "outfit_id"
    outfit_collections ||--o{ outfit_collection_items : "collection_id"
    outfit_ratings {
        bigint outfit_id PK,FK
        bigint user_id PK,FK
        smallint rating
        text feedback
        datetime created_at
        datetime updated_at
    }
    outfits ||--o{ outfit_ratings : "outfit_id"
    planner_trip_items {
        bigint trip_id PK,FK
        bigint wardrobe_item_id PK,FK
        boolean packed
        integer quantity
        datetime added_at
    }
    planner_trips ||--o{ planner_trip_items : "trip_id"
    outfit_items {
        bigint outfit_id FK
        bigint wardrobe_item_id FK
        bigint product_id FK
        varchar image_url
        varchar slot
        smallint position
        bigint id PK
    }
    outfits ||--o{ outfit_items : "outfit_id"
```

External references: `outfit_calendar.user_id` → `users`, `outfit_collections.owner_id` → `users`, `outfit_items.product_id` → `products`, `outfit_items.wardrobe_item_id` → `wardrobe_items`, `outfit_ratings.user_id` → `users`, `outfits.owner_id` → `users`, `outfits.published_post_id` → `posts`, `planner_trip_items.wardrobe_item_id` → `wardrobe_items`, `planner_trips.user_id` → `users`

## payments

```mermaid
erDiagram
    payment_webhook_events {
        varchar provider
        varchar event_id
        varchar event_type
        jsonb payload
        varchar status
        text error
        datetime processed_at
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    payments {
        bigint user_id FK
        varchar purpose
        varchar reference_type
        varchar reference_id
        bigint amount_paise
        bigint tax_paise
        bigint refunded_paise
        varchar currency
        varchar status
        varchar provider
        varchar provider_order_id
        varchar provider_payment_id
        varchar idempotency_key
        text failure_reason
        datetime captured_at
        jsonb metadata
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    refunds {
        bigint payment_id FK
        bigint amount_paise
        varchar status
        varchar provider_refund_id
        text reason
        bigint requested_by_id FK
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    payments ||--o{ refunds : "payment_id"
```

External references: `payments.user_id` → `users`, `refunds.requested_by_id` → `users`

## payouts

```mermaid
erDiagram
    payout_methods {
        bigint user_id FK
        varchar method_type
        text details_encrypted
        varchar display_masked
        boolean is_default
        datetime verified_at
        bigint id PK
        datetime created_at
        datetime updated_at
        datetime deleted_at
    }
    payout_requests {
        bigint user_id FK
        bigint method_id FK
        bigint amount_paise
        varchar currency
        varchar status
        varchar provider_reference
        bigint reviewed_by_id FK
        datetime reviewed_at
        datetime paid_at
        datetime settled_at
        text failure_reason
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    payout_methods ||--o{ payout_requests : "method_id"
```

External references: `payout_methods.user_id` → `users`, `payout_requests.reviewed_by_id` → `users`, `payout_requests.user_id` → `users`

## platform

```mermaid
erDiagram
    audit_logs {
        bigint actor_id FK
        varchar action
        varchar entity_type
        varchar entity_id
        jsonb before
        jsonb after
        text reason
        inet ip_address
        varchar request_id
        datetime created_at
        bigint id PK
    }
    platform_settings {
        varchar key
        jsonb value
        varchar description
        bigint updated_by_id FK
        bigint id PK
        datetime created_at
        datetime updated_at
    }
```

External references: `audit_logs.actor_id` → `users`, `platform_settings.updated_by_id` → `users`

## social

```mermaid
erDiagram
    content_flags {
        varchar target_type
        bigint target_id
        array reasons
        datetime created_at
        datetime reviewed_at
        bigint id PK
    }
    hashtags {
        varchar name
        integer post_count
        datetime last_used_at
        datetime created_at
        bigint id PK
    }
    collections {
        bigint owner_id FK
        varchar name
        varchar description
        boolean is_private
        varchar cover_url
        integer items_count
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    user_interest_scores {
        bigint user_id PK,FK
        varchar key PK
        float score
        datetime updated_at
    }
    posts {
        bigint author_id FK
        varchar post_type
        varchar caption
        text description
        varchar visibility
        varchar status
        datetime scheduled_at
        datetime published_at
        varchar location_name
        array categories
        array colors
        varchar occasion
        varchar season
        jsonb outfit_details
        bigint outfit_id FK
        bigint community_id FK
        bigint repost_of_id FK
        boolean is_sponsored
        bigint sponsor_brand_id FK
        varchar disclosure_label
        integer like_count
        integer comment_count
        integer share_count
        integer save_count
        integer repost_count
        bigint view_count
        float quality_score
        varchar hidden_reason
        tsvector search_vector
        bigint id PK
        datetime created_at
        datetime updated_at
        datetime deleted_at
    }
    bookmarks {
        bigint user_id PK,FK
        bigint post_id PK,FK
        datetime created_at
    }
    posts ||--o{ bookmarks : "post_id"
    collection_items {
        bigint collection_id PK,FK
        bigint post_id PK,FK
        datetime added_at
    }
    posts ||--o{ collection_items : "post_id"
    collections ||--o{ collection_items : "collection_id"
    comments {
        bigint post_id FK
        bigint author_id FK
        bigint parent_id FK
        smallint depth
        text body
        integer like_count
        integer reply_count
        varchar hidden_reason
        bigint id PK
        datetime created_at
        datetime updated_at
        datetime deleted_at
    }
    posts ||--o{ comments : "post_id"
    likes {
        bigint user_id PK,FK
        bigint post_id PK,FK
        datetime created_at
    }
    posts ||--o{ likes : "post_id"
    media_uploads {
        bigint owner_id FK
        varchar key
        varchar url
        varchar media_type
        varchar content_type
        integer width
        integer height
        bigint size
        bigint attached_post_id FK
        datetime created_at
        bigint id PK
    }
    posts |o--o{ media_uploads : "attached_post_id"
    post_brand_tags {
        bigint post_id PK,FK
        bigint brand_id PK,FK
    }
    posts ||--o{ post_brand_tags : "post_id"
    post_daily_stats {
        bigint post_id PK,FK
        date day PK
        bigint impressions
        bigint unique_viewers
        bigint profile_visits
        bigint product_clicks
        bigint saves
        bigint shares
    }
    posts ||--o{ post_daily_stats : "post_id"
    post_hashtags {
        bigint post_id PK,FK
        bigint hashtag_id PK,FK
    }
    hashtags ||--o{ post_hashtags : "hashtag_id"
    posts ||--o{ post_hashtags : "post_id"
    post_reactions {
        bigint user_id PK,FK
        bigint post_id PK,FK
        varchar emoji
        datetime created_at
    }
    posts ||--o{ post_reactions : "post_id"
    post_user_tags {
        bigint post_id PK,FK
        bigint user_id PK,FK
        float x_pct
        float y_pct
    }
    posts ||--o{ post_user_tags : "post_id"
    recommendation_events {
        bigint user_id FK
        bigint post_id FK
        varchar event
        varchar source
        datetime created_at
        bigint id PK
    }
    posts ||--o{ recommendation_events : "post_id"
    shares {
        bigint user_id FK
        bigint post_id FK
        varchar channel
        datetime created_at
        bigint id PK
    }
    posts ||--o{ shares : "post_id"
    comment_reactions {
        bigint user_id PK,FK
        bigint comment_id PK,FK
        varchar emoji
        datetime created_at
    }
    comments ||--o{ comment_reactions : "comment_id"
    mentions {
        bigint post_id FK
        bigint comment_id FK
        bigint mentioned_user_id FK
        datetime created_at
        bigint id PK
    }
    comments |o--o{ mentions : "comment_id"
    posts |o--o{ mentions : "post_id"
    post_media {
        bigint post_id FK
        bigint upload_id FK
        varchar url
        varchar media_type
        integer width
        integer height
        smallint position
        varchar alt_text
        varchar thumbnail_url
        bigint id PK
    }
    media_uploads |o--o{ post_media : "upload_id"
    posts ||--o{ post_media : "post_id"
    post_product_tags {
        bigint post_id FK
        bigint product_id FK
        float x_pct
        float y_pct
        varchar label
        bigint id PK
    }
    posts ||--o{ post_product_tags : "post_id"
```

External references: `bookmarks.user_id` → `users`, `collections.owner_id` → `users`, `comment_reactions.user_id` → `users`, `comments.author_id` → `users`, `likes.user_id` → `users`, `media_uploads.owner_id` → `users`, `mentions.mentioned_user_id` → `users`, `post_brand_tags.brand_id` → `brand_profiles`, `post_product_tags.product_id` → `products`, `post_reactions.user_id` → `users`, `post_user_tags.user_id` → `users`, `posts.author_id` → `users`, `posts.community_id` → `communities`, `posts.outfit_id` → `outfits`, `posts.sponsor_brand_id` → `brand_profiles`, `recommendation_events.user_id` → `users`, `shares.user_id` → `users`, `user_interest_scores.user_id` → `users`

## stylists

```mermaid
erDiagram
    stylists {
        bigint user_id PK,FK
        varchar headline
        text bio
        array specializations
        smallint experience_years
        array languages
        varchar city
        varchar country
        varchar timezone
        boolean offers_online
        boolean offers_in_person
        numeric rating_avg
        integer rating_count
        integer completed_bookings
        boolean is_accepting_bookings
        boolean is_verified
        datetime created_at
        datetime updated_at
    }
    styling_services {
        bigint stylist_id FK
        varchar title
        text description
        varchar category
        integer duration_minutes
        bigint price_paise
        varchar mode
        boolean is_active
        bigint id PK
        datetime created_at
        datetime updated_at
        datetime deleted_at
    }
    stylists ||--o{ styling_services : "stylist_id"
    stylist_availability_exceptions {
        bigint stylist_id FK
        date date
        boolean is_unavailable
        time start_time
        time end_time
        varchar reason
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    stylists ||--o{ stylist_availability_exceptions : "stylist_id"
    stylist_availability_rules {
        bigint stylist_id FK
        smallint weekday
        time start_time
        time end_time
        bigint id PK
    }
    stylists ||--o{ stylist_availability_rules : "stylist_id"
    stylist_portfolio_items {
        bigint stylist_id FK
        varchar title
        text description
        varchar image_url
        varchar image_key
        integer position
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    stylists ||--o{ stylist_portfolio_items : "stylist_id"
    bookings {
        bigint customer_id FK
        bigint stylist_id FK
        bigint service_id FK
        datetime start_at
        datetime end_at
        varchar mode
        varchar meeting_url
        varchar location_text
        text customer_notes
        bigint price_paise
        integer commission_bps
        bigint commission_paise
        varchar status
        varchar status_before_dispute
        bigint payment_id FK
        datetime hold_expires_at
        bigint cancelled_by_id FK
        datetime cancelled_at
        varchar cancel_reason
        bigint refund_paise
        bigint settled_paise
        datetime settled_at
        datetime completed_at
        datetime customer_confirmed_at
        datetime reminder_sent_at
        array reminders_sent
        bigint resolved_dispute_id FK
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    styling_services ||--o{ bookings : "service_id"
    stylists ||--o{ bookings : "stylist_id"
    booking_reviews {
        bigint booking_id FK
        bigint customer_id FK
        bigint stylist_id FK
        smallint rating
        text comment
        text stylist_reply
        datetime replied_at
        datetime created_at
        bigint id PK
    }
    bookings ||--o{ booking_reviews : "booking_id"
    stylists ||--o{ booking_reviews : "stylist_id"
```

External references: `booking_reviews.customer_id` → `users`, `bookings.cancelled_by_id` → `users`, `bookings.customer_id` → `users`, `bookings.payment_id` → `payments`, `bookings.resolved_dispute_id` → `disputes`, `stylists.user_id` → `users`

## subscriptions

```mermaid
erDiagram
    coupons {
        varchar code
        varchar description
        varchar discount_type
        bigint discount_value
        array applies_to_plan_codes
        integer max_redemptions
        integer redemptions
        datetime valid_from
        datetime valid_until
        boolean is_active
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    subscription_plans {
        varchar code
        varchar name
        varchar audience
        text description
        bigint price_monthly_paise
        bigint price_yearly_paise
        integer trial_days
        jsonb limits
        array features
        boolean is_default
        boolean is_active
        integer sort_order
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    subscriptions {
        bigint user_id FK
        bigint plan_id FK
        varchar status
        varchar billing_cycle
        bigint price_paise
        datetime current_period_start
        datetime current_period_end
        datetime trial_end
        boolean cancel_at_period_end
        datetime cancelled_at
        bigint coupon_id FK
        bigint scheduled_plan_id FK
        varchar scheduled_billing_cycle
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    subscription_plans |o--o{ subscriptions : "scheduled_plan_id"
    coupons |o--o{ subscriptions : "coupon_id"
    subscription_plans ||--o{ subscriptions : "plan_id"
    usage_counters {
        bigint user_id PK,FK
        varchar feature PK
        varchar period PK
        integer count
    }
```

External references: `subscriptions.user_id` → `users`, `usage_counters.user_id` → `users`

## wardrobe

```mermaid
erDiagram
    wardrobe_categories {
        varchar code PK
        varchar label
        varchar slot
        integer sort_order
    }
    wardrobe_collections {
        bigint owner_id FK
        varchar name
        text description
        bigint id PK
        datetime created_at
        datetime updated_at
    }
    wardrobe_items {
        bigint owner_id FK
        varchar name
        varchar category
        varchar subcategory
        varchar brand_name
        varchar color_primary
        array colors
        varchar pattern
        varchar material
        varchar size
        bigint price_paise
        date purchase_date
        array tags
        array seasons
        array occasions
        varchar image_url
        varchar image_key
        varchar cutout_url
        varchar cutout_key
        boolean is_favorite
        boolean is_available
        varchar unavailable_reason
        integer wear_count
        datetime last_worn_at
        varchar ai_status
        jsonb ai_attributes
        float ai_confidence
        varchar ai_suggested_category
        boolean user_corrected
        bigint duplicate_of_id FK
        text notes
        bigint id PK
        datetime created_at
        datetime updated_at
        datetime deleted_at
    }
    wardrobe_collection_items {
        bigint collection_id PK,FK
        bigint item_id PK,FK
        datetime added_at
    }
    wardrobe_items ||--o{ wardrobe_collection_items : "item_id"
    wardrobe_collections ||--o{ wardrobe_collection_items : "collection_id"
    wardrobe_wear_log {
        bigint item_id FK
        date worn_on
        bigint outfit_id FK
        datetime created_at
        bigint id PK
    }
    wardrobe_items ||--o{ wardrobe_wear_log : "item_id"
```

External references: `wardrobe_collections.owner_id` → `users`, `wardrobe_items.owner_id` → `users`, `wardrobe_wear_log.outfit_id` → `outfits`
