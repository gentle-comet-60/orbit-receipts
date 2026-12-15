#![no_std]
//! Receipt registry (Soroban), deployed on Stellar testnet.
//!
//! The live anchoring in this repository uses classic Stellar operations
//! (hash memo + ManageData) via Horizon, which needs no contract. This
//! contract is the registry version: it stores report hashes keyed by
//! digest with the anchoring account and ledger timestamp, so verification
//! becomes a single contract read instead of a transaction lookup.
//!
//! Deployed 16 Dec 2026 at
//! CAGO5BUVJPWXS3M7NZUTEBOAEFEVY4PH3LHCYAL37XLRN7E6JEZ7GVYG
//! (wasm hash 2773aa17fc0f85c4e9610efe0aba8270b0e670f04a44fe8a85fb92766f28fc0d).
//! The sample report digest is anchored in it and verify returns the
//! anchor account and ledger time. See evidence/contract.json.
//! Build with: stellar contract build
use soroban_sdk::{contract, contractimpl, contracttype, Address, BytesN, Env};

#[contracttype]
pub struct Receipt {
    pub anchor: Address,
    pub ledger_time: u64,
}

#[contracttype]
pub enum DataKey {
    Receipt(BytesN<32>),
}

#[contract]
pub struct ReceiptRegistry;

#[contractimpl]
impl ReceiptRegistry {
    /// Anchor a report digest. First anchor wins; re-anchoring the same
    /// digest returns the original receipt unchanged.
    pub fn anchor(env: Env, anchor: Address, digest: BytesN<32>) -> Receipt {
        anchor.require_auth();
        let key = DataKey::Receipt(digest);
        if let Some(existing) = env.storage().persistent().get(&key) {
            return existing;
        }
        let receipt = Receipt {
            anchor,
            ledger_time: env.ledger().timestamp(),
        };
        env.storage().persistent().set(&key, &receipt);
        receipt
    }

    /// Look up a digest. Returns None if it was never anchored.
    pub fn verify(env: Env, digest: BytesN<32>) -> Option<Receipt> {
        env.storage().persistent().get(&DataKey::Receipt(digest))
    }
}
