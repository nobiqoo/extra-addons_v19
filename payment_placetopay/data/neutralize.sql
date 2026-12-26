-- disable placetopay payment provider
UPDATE payment_provider
   SET placetopay_login = NULL,
       placetopay_secretkey = NULL,
       placetopay_login_card = NULL,
       placetopay_secretkey_card = NULL;
