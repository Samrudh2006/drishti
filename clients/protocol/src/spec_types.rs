//! The shape of the table in [`crate::spec`]: one entry per payload, one per
//! property.
//!
//! A property's schema is JSON text rather than a Rust enum of every keyword the
//! document uses. That is deliberate: the document is JSON Schema, and a second
//! model of it in Rust would be a second thing to keep true. What is typed here
//! is what a generator would otherwise get wrong - which properties a payload
//! has, which are required, which events it belongs to, which way it travels,
//! and what its examples are.

/// One `$defs` entry.
#[derive(Debug, Clone, Copy)]
pub struct Def {
    /// The `$defs` name. The Rust type of the same name carries it.
    pub name: &'static str,
    /// What this payload is for, in our words.
    pub description: Option<&'static str>,
    /// Every keyword of the entry that is not `properties`, `required`,
    /// `description`, `examples` or an `x-` key: `type`, `items`, `oneOf`,
    /// `additionalProperties`, `minItems`, `maximum`, ...
    pub body: &'static str,
    pub required: &'static [&'static str],
    /// The events this payload is the `data` of. Empty for a nested payload.
    pub events: &'static [&'static str],
    /// `client-to-brain` or `brain-to-client`; `None` for a nested payload.
    pub direction: Option<&'static str>,
    /// The Swift type the macOS client decodes this into, which is not in this
    /// repository; `None` where there is none.
    pub swift: Option<&'static str>,
    /// Whole example payloads, as JSON text.
    pub examples: &'static [&'static str],
    pub properties: &'static [Prop],
}

/// One property of a payload.
#[derive(Debug, Clone, Copy)]
pub struct Prop {
    pub name: &'static str,
    pub description: Option<&'static str>,
    /// The property's schema, as JSON text.
    pub schema: &'static str,
}
