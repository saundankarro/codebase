import pandas as pd
import numpy as np
import openpyxl
import xlrd

df = pd.read_csv("C:\\Users\\saund\\Rohit\\MBA\\QMB6358\\Kaggle\\train.csv",header=0)


print(df.head())

sales_df = pd.DataFrame({'Id': df['Id'],'SalesPrice': 21298.960 * df['GarageCars'] + 50.674 * df['GrLivArea'] + df['OverallQual'] * 27104.826 - 98832.493})

print(sales_df.head())

comparison_df = df[['Id']].merge(sales_df, on='Id')
print(comparison_df.head())

test_df = pd.read_csv("C:\\Users\\saund\\Rohit\\MBA\\QMB6358\\Kaggle\\test.csv",header=0)
test_df["TotalSF"] = test_df["TotalBsmtSF"]+test_df["1stFlrSF"]+test_df["2ndFlrSF"]
test_df["HouseAge"] = test_df["YrSold"]-test_df["YearBuilt"]
print(test_df.head())

test_prediction =  pd.DataFrame({'Id': test_df['Id'],'SalesPrice': np.exp(10.797426046+0.091010724*test_df['GarageCars']+0.107578538*test_df['OverallQual']+0.000187426*test_df['TotalSF']-0.001956259*test_df['HouseAge'])})

print(test_prediction.head())

test_prediction.to_csv('output.csv',index=False)