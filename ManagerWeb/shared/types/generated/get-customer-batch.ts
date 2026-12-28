// Generated from ManagerServer 1.0.0+8556e79d25d2b021d2196d9eb5a00cc4c345b259.
export interface paths {
    "/api4/customer-batch": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: {
            parameters: {
                query?: {
                    /** @description Specify how many items should be skipped */
                    Skip?: number | string;
                    /** @description Specify page size. Default is 50 */
                    PageSize?: number | string;
                    /** @description Specify keys which objects to retrieve */
                    Keys?: string[];
                    /** @description Name of business. If you are calling API from an extension running within IFRAME, then business does not have to be provided. Manager will automatically inject current business. This is useful when extension doesn't know business name which is typically the case. */
                    Business?: string;
                };
                header?: never;
                path?: never;
                cookie?: never;
            };
            requestBody?: never;
            responses: {
                /** @description OK */
                200: {
                    headers: {
                        [name: string]: unknown;
                    };
                    content: {
                        "application/json": components["schemas"]["BusinessObjectsResourceOfCustomer"];
                    };
                };
                /** @description Bad Request */
                400: {
                    headers: {
                        [name: string]: unknown;
                    };
                    content: {
                        "application/json": components["schemas"]["ErrorResponse"];
                    };
                };
                /** @description Unauthorized */
                401: {
                    headers: {
                        [name: string]: unknown;
                    };
                    content: {
                        "application/json": components["schemas"]["ErrorResponse"];
                    };
                };
                /** @description Forbidden */
                403: {
                    headers: {
                        [name: string]: unknown;
                    };
                    content: {
                        "application/json": components["schemas"]["ErrorResponse"];
                    };
                };
            };
        };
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
        BusinessObjectsResourceOfCustomer: {
            _links: null | {
                [key: string]: components["schemas"]["Link"];
            };
            _actions: null | {
                [key: string]: components["schemas"]["Link"];
            };
            items: null | components["schemas"]["ItemOfCustomer"][];
            /** Format: int32 */
            totalRecords: number | string;
        };
        Customer: {
            name?: null | string;
            code?: null | string;
            /** Format: double */
            creditLimit?: number | string;
            /** Format: uuid */
            currency?: null | string;
            billingAddress?: null | string;
            deliveryAddress?: null | string;
            email?: null | string;
            /** Format: uuid */
            division?: null | string;
            /** Format: uuid */
            controlAccount?: null | string;
            hasDefaultDueDateDays?: boolean;
            /** Format: int32 */
            defaultDueDateDays?: null | number | string;
            hasDefaultHourlyRate?: boolean;
            /** Format: double */
            defaultHourlyRate?: number | string;
            inactive?: boolean;
            customFields?: null | {
                [key: string]: string;
            };
            customFields2?: components["schemas"]["CustomFields"];
            /** Format: double */
            obsolete_StartingBalance2?: number | string;
            /** Format: double */
            obsolete_ExchangeRate2?: number | string;
            obsolete_ExchangeRateIsInverse2?: boolean;
            obsolete_BusinessIdentifier?: null | string;
            obsolete_SouthAfrica_VAT_Number?: null | string;
            obsolete_Philippines_TIN_Number?: null | string;
            obsolete_Telephone?: null | string;
            obsolete_Fax?: null | string;
            obsolete_Mobile?: null | string;
            obsolete_Notes?: null | string;
            obsolete_HasStartingBalance?: boolean;
            obsolete_StartingBalanceType?: components["schemas"]["StartingBalanceType"];
            /** Format: double */
            obsolete_StartingBalance?: number | string;
            obsolete_CustomerPortal?: boolean;
            hasDefaultBillingAddress?: boolean;
            defaultBillingAddress?: null | string;
            hasDefaultDeliveryAddress?: boolean;
            defaultDeliveryAddress?: null | string;
            nameWithCode?: null | string;
            text?: null | string;
            uniqueName?: null | string;
            isBillableExpense?: boolean;
            isControlAccountForInvestments?: boolean;
            isWithholdingTaxPayablePayable?: boolean;
            isAccountsReceivable?: boolean;
            isAccountsPayable?: boolean;
            isCashAtBank?: boolean;
            isInterAccountTransfers?: boolean;
            isInventoryOnHand?: boolean;
            isControlAccountForCapitalAccounts?: boolean;
            isEmployeeClearingAccount?: boolean;
            isControlAccountForSpecialAccounts?: boolean;
            isControlAccountForFixedAssets?: boolean;
            isControlAccountForFixedAssetsAccumulatedDepreciation?: boolean;
            isControlAccountForIntangibleAssets?: boolean;
            isControlAccountForIntangibleAssetsAccumulatedAmortization?: boolean;
            hasCustomers?: boolean;
            hasInvestments?: boolean;
            hasSuppliers?: boolean;
            hasFixedAssets?: boolean;
            hasIntangibleAssets?: boolean;
            isProfitAndLossAccount?: boolean;
            hasExpenseClaimPayers?: boolean;
            taxCodeEnabled?: boolean;
            divisionEnabled?: boolean;
            projectEnabled?: boolean;
            canHaveCurrencyAmount?: boolean;
            /** Format: uuid */
            key?: string;
            /** Format: int64 */
            timestamp?: number | string;
            /** Format: uuid */
            id?: string;
        };
        CustomFields: {
            strings?: null | {
                [key: string]: string;
            };
            decimals?: null | {
                [key: string]: null | number | string;
            };
            dates?: null | {
                [key: string]: null | string;
            };
            booleans?: null | {
                [key: string]: boolean;
            };
            stringArrays?: null | {
                [key: string]: string[];
            };
            images?: null | {
                [key: string]: null | string;
            };
        };
        ErrorResponse: {
            error?: null | string;
            message?: null | string;
        };
        ItemOfCustomer: {
            /** Format: uuid */
            key: string;
            item: components["schemas"]["Customer"];
            _links: null | {
                [key: string]: components["schemas"]["Link"];
            };
            _actions: null | {
                [key: string]: components["schemas"]["Link"];
            };
        };
        Link: {
            href: null | string;
        };
        StartingBalanceType: number;
    };
    responses: never;
    parameters: never;
    requestBodies: never;
    headers: never;
    pathItems: never;
}
export type $defs = Record<string, never>;
export type operations = Record<string, never>;
