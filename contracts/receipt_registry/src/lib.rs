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

#[cfg(test)]
mod test {
    use super::*;
    use soroban_sdk::testutils::{Address as _, Ledger as _};

    fn setup() -> (Env, ReceiptRegistryClient<'static>, Address) {
        let env = Env::default();
        env.mock_all_auths();
        env.ledger().with_mut(|ledger| ledger.timestamp = 1_700_000_000);
        let contract_id = env.register(ReceiptRegistry, ());
        let client = ReceiptRegistryClient::new(&env, &contract_id);
        let anchor = Address::generate(&env);
        (env, client, anchor)
    }

    #[test]
    fn anchor_then_verify_returns_anchor_and_ledger_time() {
        let (env, client, anchor) = setup();
        let digest = BytesN::from_array(&env, &[7u8; 32]);
        let receipt = client.anchor(&anchor, &digest);
        assert_eq!(receipt.anchor, anchor);
        assert_eq!(receipt.ledger_time, 1_700_000_000);
        let found = client.verify(&digest).expect("anchored digest verifies");
        assert_eq!(found.anchor, anchor);
        assert_eq!(found.ledger_time, 1_700_000_000);
    }

    #[test]
    fn unknown_digest_returns_none() {
        let (env, client, _anchor) = setup();
        let digest = BytesN::from_array(&env, &[9u8; 32]);
        assert!(client.verify(&digest).is_none());
    }

    #[test]
    fn one_bit_changed_digest_returns_none() {
        let (env, client, anchor) = setup();
        let digest = BytesN::from_array(&env, &[7u8; 32]);
        client.anchor(&anchor, &digest);
        let mut changed = [7u8; 32];
        changed[31] ^= 1;
        let changed = BytesN::from_array(&env, &changed);
        assert!(client.verify(&changed).is_none());
    }

    #[test]
    fn first_anchor_wins_on_reanchor() {
        let (env, client, anchor) = setup();
        let digest = BytesN::from_array(&env, &[3u8; 32]);
        let first = client.anchor(&anchor, &digest);
        let other = Address::generate(&env);
        env.ledger().with_mut(|ledger| ledger.timestamp = 1_700_100_000);
        let second = client.anchor(&other, &digest);
        assert_eq!(second.anchor, first.anchor);
        assert_eq!(second.ledger_time, first.ledger_time);
        let found = client.verify(&digest).expect("still verifies");
        assert_eq!(found.anchor, anchor);
        assert_eq!(found.ledger_time, 1_700_000_000);
    }

    #[test]
    fn different_digests_are_independent() {
        let (env, client, anchor) = setup();
        let one = BytesN::from_array(&env, &[1u8; 32]);
        let two = BytesN::from_array(&env, &[2u8; 32]);
        client.anchor(&anchor, &one);
        assert!(client.verify(&one).is_some());
        assert!(client.verify(&two).is_none());
        let other = Address::generate(&env);
        client.anchor(&other, &two);
        assert_eq!(client.verify(&one).unwrap().anchor, anchor);
        assert_eq!(client.verify(&two).unwrap().anchor, other);
    }
}
