# Proposed fixes, as printed by `doc-impact fix`

Real output for the 15 changes, not edited.

## Fixes for `assembly-59`

### Documents

**faq.md#Do you assemble furniture?** (It states the old assembly price of €49 instead of the new price of €59.)

- Before: Yes, our team can do it at your home for €49 per item.
- After: Yes, our team can do it at your home for €59 per item.

### Expected answers

- **q57** How much does it cost to have a wardrobe assembled at home? `['€\\s?49\\b']` -> `['€\\s?59\\b']` (The home assembly price increased from 49 to 59 euros.)
- **q58** How much would it cost to have two items assembled? `['€\\s?98\\b']` -> `['€\\s?118\\b']` (The assembly fee per item increased from 49 to 59 euros.)

### Not solved

- **q58**: the chatbot's new answer does not match ['€\\s?118\\b']

## Fixes for `battery-recycling`

### Documents

No other document needs a fix.

### Expected answers

- **q93** Do you recycle used batteries? `['don.t know']` -> `['^yes\\b']` (The documentation now states that used batteries can be left in recycling boxes at stores.)

## Fixes for `cancel-2-hours`

### Documents

**faq.md#Can I cancel my order?** (The free cancellation window was reduced from 24 hours to 2 hours.)

- Before: Yes. Cancelling is free during the first 24 hours after you place the order.
- After: Yes. Cancelling is free during the first 2 hours after you place the order.

### Expected answers

- **q62** How long do I have to cancel an order free of charge? `['\\b24\\b']` -> `['\\b2\\b']` (The free cancellation window was reduced from 24 hours to 2 hours.)
- **q63** I placed my order 20 hours ago. Can I still cancel it for free? `['^yes\\b']` -> `['^no\\b']` (The free cancellation window has been reduced from 24 hours to 2 hours.)

## Fixes for `care-plan-8`

### Documents

No other document needs a fix.

### Expected answers

- **q67** How much does Copperleaf Care cost per month? `['€\\s?6\\b']` -> `['€\\s?8\\b']` (The monthly price for Copperleaf Care has increased from 6 to 8 euros.)
- **q68** How much would I pay for a full year of Copperleaf Care? `['€\\s?72\\b']` -> `['€\\s?96\\b']` (The monthly price of Copperleaf Care increased from €6 to €8, making a full year cost €96 instead of €72.)

## Fixes for `closed-on-sundays`

### Documents

**contact.md#Chat** (Stores are now closed on Sundays, which contradicts the chat being open every day.)

- Before: Online chat is open every day until 10 pm.
- After: Online chat is open Monday to Saturday until 10 pm.

### Expected answers

- **q27** Are your stores open on Sundays? `['^yes\\b']` -> `['^no\\b']` (Stores are now closed on Sundays according to the updated opening hours.)
- **q33** What time do your stores close on Sundays? `['\\b3\\s?(:00)?\\s?p\\.?m']` -> `['^no\\b']` (Stores are now closed on Sundays.)

## Fixes for `free-shipping-75`

### Documents

**loyalty.md#Shipping benefits** (The free shipping threshold has been raised from €50 to €75.)

- Before: Gold members always get free standard shipping. Basic members get free standard shipping on orders of €50 or more.
- After: Gold members always get free standard shipping. Basic members get free standard shipping on orders of €75 or more.

### Expected answers

- **q13** How much do I need to spend to get free standard shipping? `['\\b50\\b']` -> `['\\b75\\b']` (The minimum order amount for free standard shipping has increased from 50 to 75 euros.)
- **q24** I'm a Basic club member. When do I get free standard shipping? `['\\b50\\b']` -> `['\\b75\\b']` (Basic member free shipping threshold increased from 50 to 75 euros.)
- **q30** My order comes to €60. Do I have to pay for standard shipping? `['^no\\b']` -> `['^yes\\b']` (The threshold for free standard shipping has increased from €50 to €75.)
- **q32** My order is €55. Will I get free standard shipping? `['^yes\\b']` -> `['^no\\b']` (The minimum order amount for free standard shipping for basic members increased from €50 to €75.)

## Fixes for `mattress-reworded`

### Documents

No other document needs a fix.

## Fixes for `no-france`

### Documents

**trade.md#Trade deliveries** (It states that orders are delivered to France, which contradicts the new restriction to Spain and Portugal only.)

- Before: Trade orders are delivered to Spain, Portugal and France.
- After: Trade orders are delivered to Spain and Portugal.

### Expected answers

- **q16** Do you deliver to France? `['^yes\\b']` -> `['^no\\b']` (The company no longer delivers to France.)
- **q36** Which countries do you deliver to? `['spain', 'portugal', 'france']` -> `['spain', 'portugal']` (France was removed from the list of delivery destinations.)
- **q100** Do you deliver trade orders to France? `['^yes\\b']` -> `['^no\\b']` (The company no longer delivers trade orders to France.)

## Fixes for `no-instalments`

### Documents

**faq.md#Can I pay in instalments?** (The option to pay in instalments was completely removed from the documentation.)

- Before: Yes, orders of €150 or more can be split into 3 payments without interest.
- After: No, orders cannot be paid in instalments.

### Expected answers

- **q25** What is the minimum order to pay in instalments? `['\\b150\\b']` -> `['^no\\b']` (The company no longer allows orders to be paid in instalments.)
- **q48** Can I pay in instalments? `['^yes\\b']` -> `['^no\\b']` (The company has removed the option to pay in instalments.)
- **q49** How many instalments can I split a payment into? `['\\b(three|3)\\b']` -> `['^no\\b']` (Orders can no longer be paid in instalments.)

### Not solved

- **q25**: the chatbot's new answer does not match ['^no\\b']

## Fixes for `outlet-returns`

### Documents

**returns.md#Items that cannot be returned** (It states that clearance items cannot be returned, which contradicts the new policy allowing returns within 7 days.)

- Before: Opened mattresses, custom-made furniture and clearance items cannot be returned.
- After: Opened mattresses and custom-made furniture cannot be returned.

### Expected answers

- **q82** Can I return a clearance item? `['^no\\b']` -> `['^yes\\b']` (Clearance items can now be returned within 7 days of delivery.)

## Fixes for `phone-until-5`

### Documents

No other document needs a fix.

### Expected answers

- **q72** Until what time can I call customer service? `['\\b6\\s?(:00)?\\s?p\\.?m']` -> `['\\b5\\s?(:00)?\\s?p\\.?m']` (Customer service closing time changed from 6 pm to 5 pm.)

## Fixes for `refunds-10-days`

### Documents

**payments.md#Card refunds** (The refund timeline has been updated to 10 business days.)

- Before: Card refunds are issued within 5 business days of the return reaching our warehouse.
- After: Card refunds are issued within 10 business days of the return reaching our warehouse.

### Expected answers

- **q06** How long does a refund take once my return reaches your warehouse? `['\\b(5|five)\\b']` -> `['\\b(10|ten)\\b']` (The refund processing time has been updated from 5 business days to 10 business days.)
- **q26** I paid by card. How long does the refund take after you receive my return? `['\\b(5|five)\\b']` -> `['\\b(10|ten)\\b']` (Card refund processing time increased from 5 to 10 business days.)

## Fixes for `returns-14-days`

### Documents

**gifts.md#Returning a gift** (It mentions the old 30-day return window instead of the new 14-day limit.)

- Before: Gift recipients can return a gift within 30 days of delivery. They receive store credit.
- After: Gift recipients can return a gift within 14 days of delivery. They receive store credit.

**stores.md#Returning online orders in store** (It references the outdated 30-day delivery return window.)

- Before: Bring the item and your order number to any store within 30 days of delivery.
- After: Bring the item and your order number to any store within 14 days of delivery.

**loyalty.md#Extended returns for Gold** (It relies on the outdated 30-day standard return window as a baseline.)

- Before: Gold members can return items within 60 days of delivery, instead of the usual 30 days.
- After: Gold members can return items within 60 days of delivery, instead of the usual 14 days.

### Expected answers

- **q01** How many days do I have to return something I bought online? `['\\b30\\b']` -> `['\\b14\\b']` (The standard return window was updated from 30 days to 14 days of delivery.)
- **q05** My sofa was delivered three weeks ago and I changed my mind. Can I still return it? `['^yes\\b']` -> `['^no\\b']` (The standard return window was reduced from 30 days to 14 days, so a sofa delivered three weeks (21 days) ago can no longer be returned.)
- **q10** I received a gift I don't like. How long do I have to return it? `['\\b30\\b']` -> `['\\b14\\b']` (The return window for gifts was reduced from 30 days to 14 days.)
- **q28** How long do I have to return an online order at a store? `['\\b30\\b']` -> `['\\b14\\b']` (The return window for online orders in store was changed from 30 days to 14 days.)
- **q31** Can I still return an unused lamp 20 days after delivery? `['^yes\\b']` -> `['^no\\b']` (The standard return window was reduced from 30 days to 14 days.)

## Fixes for `samples-3`

### Documents

**faq.md#Can I see a fabric before buying?** (It states the limit is 5 samples, but the new limit is 3.)

- Before: Yes, you can order up to 5 free fabric samples.
- After: Yes, you can order up to 3 free fabric samples.

### Expected answers

- **q94** How many free fabric samples can I order? `['\\b(five|5)\\b']` -> `['\\b(three|3)\\b']` (The maximum number of free fabric samples that can be ordered has been reduced from 5 to 3.)

## Fixes for `warranty-typo`

### Documents

No other document needs a fix.
