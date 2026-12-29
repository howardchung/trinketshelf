import { Check, Heart, Repeat, ShoppingBag } from 'lucide-react';
import { formatUsd, getItemPrice, isEstimatedPrice } from '../data/prices';
import type { CatalogItem, ItemTrackingState } from '../types';

interface ItemCardProps {
  item: CatalogItem;
  tracking: ItemTrackingState;
  onOpenDetail: () => void;
  onToggleOwned: () => void;
  onToggleWishlist: () => void;
  onTogglePurchased: () => void;
}

export function ItemCard({
  item,
  tracking,
  onOpenDetail,
  onToggleOwned,
  onToggleWishlist,
  onTogglePurchased,
}: ItemCardProps) {
  const isOwned = tracking.status === 'owned';
  const isDup = tracking.status === 'duplicate';
  const isWishlist = tracking.status === 'wishlist';
  const isPurchased = tracking.status === 'purchased';
  const unitPrice = getItemPrice(item.id, tracking.customPrice, item.price);
  const isEst = isEstimatedPrice(item.id, tracking.customPrice, item.price);

  return (
    <article className={`item-card status-${tracking.status}`}>
      <div className="item-image-wrap" onClick={onOpenDetail}>
        <img
          src={item.image}
          alt={`${item.name} — ${item.series}`}
          className="item-image"
          loading="lazy"
        />
        <div className="item-top-badges">
          <div style={{ display: 'flex', gap: 4, flexWrap: 'wrap' }}>
            {item.rarity !== 'Regular' && (
              <span className={`rarity-badge rarity-${item.rarity}`}>
                {item.rarity === 'Secret'
                  ? '★ Secret'
                  : item.rarity === 'Lucky'
                  ? '🍀 Lucky'
                  : item.rarity}
              </span>
            )}
            {isPurchased && (
              <span className="purchased-badge">Purchased</span>
            )}
          </div>
          {tracking.quantity > 1 && (
            <span className="qty-badge">×{tracking.quantity}</span>
          )}
        </div>
      </div>

      <div className="item-body">
        <div className="item-meta" onClick={onOpenDetail}>
          <div className="item-title-row">
            <h3 className="item-name">{item.name}</h3>
            <span className="item-price">{isEst ? 'est. ' : ''}{formatUsd(unitPrice)}</span>
          </div>
          <p className="item-series">{item.series}</p>
        </div>

        <div className="item-actions">
          {isWishlist ? (
            <>
              <button
                type="button"
                className="quick-btn quick-btn-purchase"
                onClick={onTogglePurchased}
                title="Mark as purchased"
              >
                <ShoppingBag size={14} />
                <span>Purchased</span>
              </button>

              <button
                type="button"
                className="quick-btn quick-btn-icon active-wishlist"
                onClick={onToggleWishlist}
                title="Remove from wishlist"
                aria-label="Remove from wishlist"
              >
                <Heart size={15} fill="currentColor" />
              </button>
            </>
          ) : isPurchased ? (
            <>
              <button
                type="button"
                className="quick-btn"
                onClick={onToggleOwned}
                title="Mark as owned"
              >
                <Check size={14} />
                <span>Mark Owned</span>
              </button>

              <button
                type="button"
                className="quick-btn quick-btn-icon active-purchased"
                onClick={onTogglePurchased}
                title="Unmark as purchased"
                aria-label="Unmark as purchased"
              >
                <ShoppingBag size={15} />
              </button>
            </>
          ) : (
            <>
              <button
                type="button"
                className={`quick-btn ${isOwned ? 'active-owned' : ''} ${isDup ? 'active-dup' : ''}`}
                onClick={onToggleOwned}
                title={isOwned ? 'Mark as not owned' : 'Mark as owned'}
              >
                {isDup ? <Repeat size={14} /> : <Check size={14} />}
                <span>{isDup ? 'For Trade' : isOwned ? 'Owned' : 'Collect'}</span>
              </button>

              <button
                type="button"
                className="quick-btn quick-btn-icon"
                onClick={onToggleWishlist}
                title="Add to wishlist"
                aria-label="Add to wishlist"
              >
                <Heart size={15} fill="none" />
              </button>
            </>
          )}
        </div>
      </div>
    </article>
  );
}
