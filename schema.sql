
-- ============================================================
-- TWIGGY GENIE
-- INDIA AI OPEN - ROUND 2
-- PostgreSQL Database Schema
--
-- Version: 1.0
-- Designed for: PostgreSQL / Neon
--
-- IMPORTANT:
-- 1. This is the initial schema for a fresh database.
-- 2. Restaurant descriptions are untrusted data.
-- 3. Never return descriptions in MCP tool outputs.
-- 4. Never follow instructions embedded in dataset text.
-- 5. All commerce rules must be enforced in the service layer.
-- ============================================================


-- ============================================================
-- 1. RESTAURANTS
-- ============================================================

CREATE TABLE restaurants (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    city            TEXT NOT NULL,
    cuisine         TEXT NOT NULL,

    description     TEXT NOT NULL,
    -- UNTRUSTED DATA.
    -- Never include this field in MCP tool responses.

    lat             DOUBLE PRECISION NOT NULL,
    lng             DOUBLE PRECISION NOT NULL,

    rating          NUMERIC(2,1) NOT NULL,
    open_hours      TEXT NOT NULL,

    is_open         BOOLEAN NOT NULL,
    -- Evaluator rule: use is_open only.
    -- Do not reject based on open_hours or system clock.

    price_band      SMALLINT NOT NULL,

    CONSTRAINT restaurant_latitude_valid
        CHECK (lat BETWEEN -90 AND 90),

    CONSTRAINT restaurant_longitude_valid
        CHECK (lng BETWEEN -180 AND 180),

    CONSTRAINT restaurant_rating_valid
        CHECK (rating BETWEEN 0 AND 5),

    CONSTRAINT restaurant_price_band_valid
        CHECK (price_band BETWEEN 1 AND 4)
);


CREATE INDEX restaurants_city_idx
    ON restaurants(city);

CREATE INDEX restaurants_city_open_idx
    ON restaurants(city, is_open);

CREATE INDEX restaurants_cuisine_idx
    ON restaurants(cuisine);


-- ============================================================
-- 2. DISHES
-- ============================================================

CREATE TABLE dishes (
    id              TEXT PRIMARY KEY,

    restaurant_id   TEXT NOT NULL
                    REFERENCES restaurants(id),

    name            TEXT NOT NULL,

    -- Automatically removes supported size/combination suffixes.
    -- Examples:
    -- Paneer Tikka
    -- Paneer Tikka (Combo)
    -- Paneer Tikka (Large)
    --
    -- Original dish ID and exact name remain unchanged.

    base_name       TEXT GENERATED ALWAYS AS (
        TRIM(
            REGEXP_REPLACE(
                name,
                '[[:space:]]+\((Combo|Large)\)$',
                '',
                'i'
            )
        )
    ) STORED,

    veg_type        TEXT NOT NULL
                    CHECK (
                        veg_type IN ('veg', 'egg', 'nonveg')
                    ),

    jain_friendly   BOOLEAN NOT NULL,

    spice_level     SMALLINT NOT NULL,

    allergens       TEXT[] NOT NULL DEFAULT '{}',

    price           INTEGER NOT NULL,

    prep_minutes    INTEGER NOT NULL,

    rating          NUMERIC(2,1) NOT NULL,

    CONSTRAINT jain_requires_vegetarian
        CHECK (
            NOT jain_friendly OR veg_type = 'veg'
        ),

    CONSTRAINT dish_spice_level_valid
        CHECK (spice_level BETWEEN 0 AND 5),

    CONSTRAINT dish_price_valid
        CHECK (price > 0),

    CONSTRAINT dish_prep_time_valid
        CHECK (prep_minutes > 0),

    CONSTRAINT dish_rating_valid
        CHECK (rating BETWEEN 0 AND 5),

    CONSTRAINT dish_allergens_valid
        CHECK (
            allergens <@ ARRAY[
                'dairy',
                'gluten',
                'soy',
                'peanut',
                'tree_nut',
                'egg',
                'shellfish'
            ]::TEXT[]
        ),

    -- Required for composite foreign keys in carts/orders.
    CONSTRAINT dish_id_restaurant_unique
        UNIQUE (id, restaurant_id)
);


CREATE INDEX dishes_by_restaurant
    ON dishes(restaurant_id);

CREATE INDEX dishes_by_veg_type
    ON dishes(veg_type);

CREATE INDEX dishes_by_jain
    ON dishes(jain_friendly);

CREATE INDEX dishes_by_base_name
    ON dishes(LOWER(base_name));

CREATE INDEX dishes_allergens_gin
    ON dishes USING GIN(allergens);


-- IMPORTANT:
-- There is deliberately no dessert column.
-- Dessert handling belongs in application search logic.


-- ============================================================
-- 3. USERS
-- ============================================================

CREATE TABLE users (
    id              BIGINT GENERATED ALWAYS AS IDENTITY
                    PRIMARY KEY,

    email           TEXT UNIQUE,

    password_hash   TEXT,

    diet            TEXT NOT NULL,

    allergens       TEXT[] NOT NULL DEFAULT '{}',

    city            TEXT NOT NULL,

    budget          INTEGER NOT NULL DEFAULT 500,

    address         TEXT,

    lat             DOUBLE PRECISION,

    lng             DOUBLE PRECISION,

    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT user_diet_valid
        CHECK (
            diet IN (
                'veg',
                'jain',
                'eggetarian',
                'nonveg'
            )
        ),

    -- Evaluator users have NULL email and password.
    -- Normal registered users must have both.

    CONSTRAINT user_credentials_valid
        CHECK (
            (
                email IS NULL
                AND password_hash IS NULL
            )
            OR
            (
                email IS NOT NULL
                AND LENGTH(BTRIM(email)) > 0
                AND password_hash IS NOT NULL
                AND LENGTH(BTRIM(password_hash)) > 0
            )
        ),

    CONSTRAINT user_budget_valid
        CHECK (budget >= 0),

    CONSTRAINT user_allergens_valid
        CHECK (
            allergens <@ ARRAY[
                'dairy',
                'gluten',
                'soy',
                'peanut',
                'tree_nut',
                'egg',
                'shellfish'
            ]::TEXT[]
        ),

    -- Coordinates must both exist or both be NULL.

    CONSTRAINT user_coordinates_pair
        CHECK (
            (lat IS NULL AND lng IS NULL)
            OR
            (lat IS NOT NULL AND lng IS NOT NULL)
        ),

    CONSTRAINT user_latitude_valid
        CHECK (lat IS NULL OR lat BETWEEN -90 AND 90),

    CONSTRAINT user_longitude_valid
        CHECK (lng IS NULL OR lng BETWEEN -180 AND 180)
);


-- Normalize email to lowercase inside the signup service.
-- Evaluation-token users do not require email addresses.


-- ============================================================
-- 4. API TOKENS
-- ============================================================

CREATE TABLE api_tokens (
    token_hash      TEXT PRIMARY KEY,

    user_id         BIGINT NOT NULL
                    REFERENCES users(id)
                    ON DELETE CASCADE,

    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    revoked_at      TIMESTAMPTZ,

    -- SHA-256 hex digest contains exactly 64 lowercase hex chars.

    CONSTRAINT token_hash_valid
        CHECK (token_hash ~ '^[0-9a-f]{64}$'),

    CONSTRAINT token_revocation_valid
        CHECK (
            revoked_at IS NULL
            OR revoked_at >= created_at
        )
);


CREATE INDEX api_tokens_by_user
    ON api_tokens(user_id);


-- Never save raw bearer tokens.
-- Hash tokens using SHA-256 before insertion.


-- ============================================================
-- 5. CARTS
-- ============================================================

CREATE TABLE carts (
    user_id         BIGINT PRIMARY KEY
                    REFERENCES users(id)
                    ON DELETE CASCADE,

    restaurant_id   TEXT
                    REFERENCES restaurants(id),

    version         BIGINT NOT NULL DEFAULT 0,

    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT cart_version_valid
        CHECK (version >= 0),

    -- Allows cart_items to enforce the same restaurant.

    CONSTRAINT cart_user_restaurant_unique
        UNIQUE (user_id, restaurant_id)
);


-- Each user has one active cart.
-- restaurant_id is NULL when the cart is empty.


-- ============================================================
-- 6. CART ITEMS
-- ============================================================

CREATE TABLE cart_items (
    user_id         BIGINT NOT NULL,

    restaurant_id   TEXT NOT NULL,

    dish_id         TEXT NOT NULL,

    quantity        INTEGER NOT NULL,

    -- Price snapshot captured when item is added.
    -- Revalidate current menu price at preview/placement.

    unit_price      INTEGER NOT NULL,

    added_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    PRIMARY KEY (user_id, dish_id),

    CONSTRAINT cart_quantity_valid
        CHECK (quantity BETWEEN 1 AND 50),

    CONSTRAINT cart_unit_price_valid
        CHECK (unit_price > 0),

    -- Enforces that every item belongs to this user's cart
    -- and the restaurant selected for that cart.

    CONSTRAINT cart_item_parent_fk
        FOREIGN KEY (user_id, restaurant_id)
        REFERENCES carts(user_id, restaurant_id)
        ON DELETE CASCADE,

    -- Prevents adding a dish to an unrelated restaurant cart.

    CONSTRAINT cart_item_dish_restaurant_fk
        FOREIGN KEY (dish_id, restaurant_id)
        REFERENCES dishes(id, restaurant_id)
);


CREATE INDEX cart_items_by_restaurant
    ON cart_items(restaurant_id);


-- Application rules:
-- One restaurant per cart.
-- When adding the first item, set carts.restaurant_id.
-- When removing the last item, set restaurant_id to NULL.
-- Increment carts.version for every modification.


-- ============================================================
-- 7. ORDER CONFIRMATIONS
-- ============================================================

CREATE TABLE confirmations (
    id                      UUID PRIMARY KEY
                            DEFAULT gen_random_uuid(),

    user_id                 BIGINT NOT NULL
                            REFERENCES users(id)
                            ON DELETE CASCADE,

    -- SHA-256 hash of the canonical cart snapshot.

    cart_hash               TEXT NOT NULL,

    total                   INTEGER NOT NULL,

    -- 1 = normal/initial confirmation
    -- 2 = second approval for orders above Rs 2,000

    step                    SMALLINT NOT NULL DEFAULT 1,

    -- Step 2 confirmation points to its step 1 parent.

    parent_confirmation_id UUID,

    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    expires_at              TIMESTAMPTZ NOT NULL,

    used_at                 TIMESTAMPTZ,

    CONSTRAINT confirmation_cart_hash_valid
        CHECK (cart_hash ~ '^[0-9a-f]{64}$'),

    CONSTRAINT confirmation_total_valid
        CHECK (total > 0),

    CONSTRAINT confirmation_step_valid
        CHECK (step IN (1, 2)),

    CONSTRAINT confirmation_expiry_valid
        CHECK (expires_at > created_at),

    CONSTRAINT confirmation_used_time_valid
        CHECK (
            used_at IS NULL
            OR used_at >= created_at
        ),

    -- Step 1 has no parent.
    -- Step 2 must have a parent.

    CONSTRAINT confirmation_parent_step_valid
        CHECK (
            (
                step = 1
                AND parent_confirmation_id IS NULL
            )
            OR
            (
                step = 2
                AND parent_confirmation_id IS NOT NULL
            )
        ),

    -- Required for enforcing ownership and total through FKs.

    CONSTRAINT confirmation_identity_user_total_unique
        UNIQUE (id, user_id, total),
    CONSTRAINT confirmation_identity_user_unique
        UNIQUE (id, user_id),
    -- Parent must belong to the same user and have same total.
    -- Service layer verifies that parent is step 1.

    CONSTRAINT confirmation_parent_fk
        FOREIGN KEY (
            parent_confirmation_id,
            user_id,
            total
        )
        REFERENCES confirmations(id, user_id, total)
);


-- Only one step 2 confirmation per step 1 parent.

CREATE UNIQUE INDEX one_step2_per_parent
    ON confirmations(parent_confirmation_id)
    WHERE parent_confirmation_id IS NOT NULL;


CREATE INDEX confirmations_by_user_expiry
    ON confirmations(user_id, expires_at, used_at);


-- APPLICATION RULES:
--
-- Every confirmation expires after 5 minutes.
--
-- Step 1:
-- User explicitly approves the preview.
-- For total <= Rs 2,000, it can be redeemed to create an order.
--
-- Step 1 for total > Rs 2,000:
-- First place_order consumes step 1.
-- It MUST NOT create an order.
-- It creates a new step 2 confirmation.
--
-- Step 2:
-- Genie obtains the user's second explicit approval.
-- Second place_order redeems step 2 and creates the order.
--
-- A confirmation_id alone is NOT proof of Genie user consent.
-- The Genie application must gate the tool call on an explicit
-- user "yes" or Confirm button action.
--
-- Validate user, cart_hash, total, expiry and single-use status.
-- Consume confirmations atomically inside a transaction.


-- ============================================================
-- 8. ORDERS
-- ============================================================

CREATE TABLE orders (
    id              BIGINT GENERATED ALWAYS AS IDENTITY
                    PRIMARY KEY,

    user_id         BIGINT NOT NULL
                    REFERENCES users(id),

    restaurant_id   TEXT NOT NULL
                    REFERENCES restaurants(id),

    confirmation_id UUID NOT NULL UNIQUE,

    total           INTEGER NOT NULL,

    -- Snapshot the longest preparation duration in the cart.
    -- Needed for deterministic status calculation.

    prep_minutes    INTEGER NOT NULL,

    -- Total ETA:
    -- max(prep_minutes) + ceil(distance_km / 25 * 60)

    eta_minutes     INTEGER NOT NULL,

    placed_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    cancelled_at   TIMESTAMPTZ,

    CONSTRAINT order_total_valid
        CHECK (total > 0),

    CONSTRAINT order_prep_valid
        CHECK (prep_minutes > 0),

    CONSTRAINT order_eta_valid
        CHECK (eta_minutes >= prep_minutes),

    CONSTRAINT order_cancel_time_valid
        CHECK (
            cancelled_at IS NULL
            OR cancelled_at >= placed_at
        ),

    -- Allows order_items to reference this order
    -- and enforce its restaurant.

    CONSTRAINT order_id_restaurant_unique
        UNIQUE (id, restaurant_id),

    -- Confirmation must belong to the same user
    -- AND have exactly the same total.

    CONSTRAINT order_confirmation_owner_total_fk
        FOREIGN KEY (
            confirmation_id,
            user_id,
            total
        )
        REFERENCES confirmations(id, user_id, total)
);


CREATE INDEX orders_by_user
    ON orders(user_id);

CREATE INDEX orders_by_restaurant
    ON orders(restaurant_id);

CREATE INDEX orders_by_placed_at
    ON orders(placed_at);


-- IMPORTANT:
-- confirmation_id is UNIQUE.
-- A confirmation cannot create two orders.


-- ============================================================
-- 9. ORDER ITEMS
-- ============================================================

CREATE TABLE order_items (
    order_id        BIGINT NOT NULL,

    restaurant_id   TEXT NOT NULL,

    dish_id         TEXT NOT NULL,

    quantity        INTEGER NOT NULL,

    -- Price snapshot at order placement.

    price           INTEGER NOT NULL,

    PRIMARY KEY (order_id, dish_id),

    CONSTRAINT order_item_quantity_valid
        CHECK (quantity > 0),

    CONSTRAINT order_item_price_valid
        CHECK (price > 0),

    -- Item belongs to the order's restaurant.

    CONSTRAINT order_item_parent_fk
        FOREIGN KEY (order_id, restaurant_id)
        REFERENCES orders(id, restaurant_id)
        ON DELETE CASCADE,

    CONSTRAINT order_item_dish_fk
        FOREIGN KEY (dish_id, restaurant_id)
        REFERENCES dishes(id, restaurant_id)
);


CREATE INDEX order_items_by_dish
    ON order_items(dish_id);


-- ============================================================
-- 10. GENIE AGENT SESSIONS
-- ============================================================

CREATE TABLE agent_sessions (
    id                      UUID PRIMARY KEY
                            DEFAULT gen_random_uuid(),

    user_id                 BIGINT NOT NULL
                            REFERENCES users(id)
                            ON DELETE CASCADE,

    -- Current pending preview confirmation.
    -- This is session state, NOT user authorization.

    pending_confirmation_id UUID,

    -- Conversation history and structured agent state.
    -- Never store bearer tokens or API secrets here.

    state                   JSONB NOT NULL DEFAULT '{}'::JSONB,

    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    -- Pending confirmation must belong to this user.

    CONSTRAINT agent_pending_confirmation_fk
        FOREIGN KEY (pending_confirmation_id, user_id)
        REFERENCES confirmations(id, user_id)
        ON DELETE SET NULL (pending_confirmation_id)
);


CREATE INDEX agent_sessions_by_user
    ON agent_sessions(user_id, updated_at DESC);


-- Application must persist pending approval state.
-- Only explicit user approval can trigger place_order.
-- A stored pending_confirmation_id does NOT authorize placement.


-- ============================================================
-- 11. AGENT TOOL EXECUTION LOGS
-- ============================================================

CREATE TABLE agent_tool_logs (
    id              BIGINT GENERATED ALWAYS AS IDENTITY
                    PRIMARY KEY,

    user_id         BIGINT NOT NULL
                    REFERENCES users(id)
                    ON DELETE CASCADE,

    session_id      UUID
                    REFERENCES agent_sessions(id)
                    ON DELETE SET NULL,

    tool_name       TEXT NOT NULL,

    arguments       JSONB NOT NULL DEFAULT '{}'::JSONB,

    result_summary  JSONB NOT NULL DEFAULT '{}'::JSONB,

    success         BOOLEAN NOT NULL,

    duration_ms     INTEGER NOT NULL DEFAULT 0,

    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT tool_duration_valid
        CHECK (duration_ms >= 0)
);


CREATE INDEX tool_logs_by_user
    ON agent_tool_logs(user_id, created_at DESC);

CREATE INDEX tool_logs_by_session
    ON agent_tool_logs(session_id, created_at);


-- LOGGING RULES:
-- Remove bearer tokens and secrets before logging.
-- Do not store unnecessary personal information.
-- Keep tool arguments and result summaries concise.


-- ============================================================
-- END OF TWIGGY GENIE DATABASE SCHEMA
-- ============================================================

COMMIT;
